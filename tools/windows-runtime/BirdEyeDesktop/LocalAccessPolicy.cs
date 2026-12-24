using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;

class AllowedWorkspaceEntry {
  public string path { get; set; }
  public string permission { get; set; } // "read_only" or "write_allowed"
  public bool? lbe_enabled { get; set; } // default true: LBE governance/guards apply to this workspace
}

class LocalPolicyData {
  public int schema_version { get; set; }
  public bool system_access { get; set; }
  public bool paused { get; set; }
  public List<AllowedWorkspaceEntry> allowed_paths { get; set; }
  public List<string> skills_paths { get; set; }
  public string updated_at { get; set; }
}

static class LocalAccessPolicy {
  static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = 4000000 };

  static string ReadDesktopSetting(string envVar, string key, string fallback) {
    try {
      string envVal = Environment.GetEnvironmentVariable(envVar);
      if (!String.IsNullOrWhiteSpace(envVal)) return envVal.Trim();
    } catch { }
    try {
      string p = Path.Combine(BirdEyeDir, "desktop-settings.json");
      if (File.Exists(p)) {
        var obj = Json.Deserialize<Dictionary<string, object>>(File.ReadAllText(p, Encoding.UTF8));
        if (obj != null && obj.ContainsKey(key) && obj[key] != null) {
          string v = Convert.ToString(obj[key]).Trim();
          if (!String.IsNullOrEmpty(v)) return v;
        }
      }
    } catch { }
    return fallback;
  }

  public static string ShareUnc {
    get { return ReadDesktopSetting("BIRDEYE_SHARE_UNC", "share_unc", ""); }
  }

  public static string GatewayBaseUrl {
    get { return ReadDesktopSetting("BIRDEYE_GATEWAY_URL", "gateway_url", "http://127.0.0.1:8766").TrimEnd('/'); }
  }

  public static string GatewayHealthUrl {
    get { return GatewayBaseUrl + "/health"; }
  }

  public static string ControlCenterUrl {
    get { return GatewayBaseUrl + "/control"; }
  }

  public static string OracleSshHost {
    get { return ReadDesktopSetting("BIRDEYE_ORACLE_SSH_HOST", "oracle_ssh_host", "oracle"); }
  }

  public static string OracleInstallRoot {
    get { return ReadDesktopSetting("BIRDEYE_ORACLE_INSTALL_ROOT", "oracle_install_root", "/opt/birdeye").TrimEnd('/'); }
  }

  public static string BirdEyeDir {
    get {
      return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "BirdEye");
    }
  }

  public static string PolicyPath {
    get { return Path.Combine(BirdEyeDir, "local-access-policy.json"); }
  }

  public static string CredentialPath {
    get { return Path.Combine(BirdEyeDir, "smb-credentials.dpapi"); }
  }

  public static LocalPolicyData Load() {
    try {
      if (File.Exists(PolicyPath)) {
        var raw = File.ReadAllText(PolicyPath, Encoding.UTF8);
        var data = Json.Deserialize<LocalPolicyData>(raw);
        if (data != null) {
          if (data.allowed_paths == null) data.allowed_paths = new List<AllowedWorkspaceEntry>();
          if (data.skills_paths == null) data.skills_paths = new List<string>();
          data.schema_version = 1;
          return data;
        }
      }
    } catch { }
    return new LocalPolicyData {
      schema_version = 1,
      system_access = false,
      paused = false,
      allowed_paths = new List<AllowedWorkspaceEntry>(),
      skills_paths = new List<string>(),
      updated_at = DateTime.UtcNow.ToString("o")
    };
  }

  public static void Save(LocalPolicyData policy) {
    Directory.CreateDirectory(BirdEyeDir);
    if (policy.allowed_paths == null) policy.allowed_paths = new List<AllowedWorkspaceEntry>();
    if (policy.skills_paths == null) policy.skills_paths = new List<string>();
    policy.schema_version = 1;
    policy.updated_at = DateTime.UtcNow.ToString("o");
    var payload = Json.Serialize(policy);
    var tmp = PolicyPath + ".tmp";
    File.WriteAllText(tmp, payload, new UTF8Encoding(false));
    if (File.Exists(PolicyPath)) {
      File.Replace(tmp, PolicyPath, null);
    } else {
      File.Move(tmp, PolicyPath);
    }
  }

  public static bool AddPath(LocalPolicyData policy, string folderPath, string permission, bool saveLocal = true) {
    if (String.IsNullOrWhiteSpace(folderPath)) return false;
    string full = folderPath.Trim();
    if (saveLocal) {
      try { full = Path.GetFullPath(full).TrimEnd('\\'); } catch { return false; }
    } else {
      full = full.Replace('/', '\\').TrimEnd('\\');
    }
    if (full.Length == 2 && full[1] == ':') full += "\\";
    if (policy.allowed_paths == null) policy.allowed_paths = new List<AllowedWorkspaceEntry>();
    var existing = policy.allowed_paths.FirstOrDefault(e =>
      e != null && String.Equals(e.path, full, StringComparison.OrdinalIgnoreCase));
    string perm = (permission == "write_allowed") ? "write_allowed" : "read_only";
    if (existing != null) {
      existing.permission = perm;
      if (!existing.lbe_enabled.HasValue) existing.lbe_enabled = true;
    } else {
      policy.allowed_paths.Add(new AllowedWorkspaceEntry { path = full, permission = perm, lbe_enabled = true });
    }
    if (saveLocal) Save(policy);
    return true;
  }

  public static bool TogglePathLbe(LocalPolicyData policy, string folderPath, bool saveLocal = true) {
    if (policy.allowed_paths == null) return false;
    var entry = policy.allowed_paths.FirstOrDefault(e =>
      e != null && String.Equals(e.path, folderPath, StringComparison.OrdinalIgnoreCase));
    if (entry == null) return false;
    bool cur = entry.lbe_enabled.HasValue ? entry.lbe_enabled.Value : true;
    entry.lbe_enabled = !cur;
    if (saveLocal) Save(policy);
    return true;
  }

  public static bool RemovePath(LocalPolicyData policy, string folderPath, bool saveLocal = true) {
    if (policy.allowed_paths == null) return false;
    int removed = policy.allowed_paths.RemoveAll(e =>
      e != null && String.Equals(e.path, folderPath, StringComparison.OrdinalIgnoreCase));
    if (removed > 0 && saveLocal) Save(policy);
    return removed > 0;
  }

  public static bool AddSkillsPath(LocalPolicyData policy, string folderPath, bool saveLocal = true) {
    if (String.IsNullOrWhiteSpace(folderPath)) return false;
    string full = folderPath.Trim();
    if (saveLocal) {
      try { full = Path.GetFullPath(full).TrimEnd('\\'); } catch { return false; }
    } else {
      full = full.Replace('/', '\\').TrimEnd('\\');
    }
    if (full.Length == 2 && full[1] == ':') full += "\\";
    if (policy.skills_paths == null) policy.skills_paths = new List<string>();
    if (!policy.skills_paths.Any(p => String.Equals(p, full, StringComparison.OrdinalIgnoreCase))) {
      policy.skills_paths.Add(full);
    }
    if (saveLocal) Save(policy);
    return true;
  }

  public static bool RemoveSkillsPath(LocalPolicyData policy, string folderPath, bool saveLocal = true) {
    if (policy.skills_paths == null) return false;
    int removed = policy.skills_paths.RemoveAll(p =>
      String.Equals(p, folderPath, StringComparison.OrdinalIgnoreCase));
    if (removed > 0 && saveLocal) Save(policy);
    return removed > 0;
  }

  public static bool TogglePathPermission(LocalPolicyData policy, string folderPath, bool saveLocal = true) {
    if (policy.allowed_paths == null) return false;
    var entry = policy.allowed_paths.FirstOrDefault(e =>
      e != null && String.Equals(e.path, folderPath, StringComparison.OrdinalIgnoreCase));
    if (entry == null) return false;
    entry.permission = (entry.permission == "write_allowed") ? "read_only" : "write_allowed";
    if (saveLocal) Save(policy);
    return true;
  }

  public static void SaveSmbCredentials(string username, string password) {
    Directory.CreateDirectory(BirdEyeDir);
    var plain = Encoding.UTF8.GetBytes(username.Trim() + "\n" + password);
    var encrypted = ProtectedData.Protect(plain, null, DataProtectionScope.CurrentUser);
    File.WriteAllBytes(CredentialPath, encrypted);
  }

  public static bool TryLoadSmbCredentials(out string username, out string password) {
    username = "";
    password = "";
    try {
      if (File.Exists(CredentialPath)) {
        var enc = File.ReadAllBytes(CredentialPath);
        var plain = Encoding.UTF8.GetString(ProtectedData.Unprotect(enc, null, DataProtectionScope.CurrentUser));
        var parts = plain.Split(new[] { '\n' }, 2);
        if (parts.Length == 2) {
          username = parts[0].Trim();
          password = parts[1];
          return !String.IsNullOrEmpty(username) && !String.IsNullOrEmpty(password);
        }
      }
    } catch { }
    try {
      var legacy = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".ssh", "birdeye_smb_password.txt");
      if (File.Exists(legacy)) {
        var lines = File.ReadAllLines(legacy);
        if (lines.Length >= 2) {
          username = lines[0].Trim();
          password = lines[1].Trim();
          return !String.IsNullOrEmpty(username) && !String.IsNullOrEmpty(password);
        }
      }
    } catch { }
    return false;
  }

  public static string DefaultSmbUsername() {
    string u, p;
    if (TryLoadSmbCredentials(out u, out p) && !String.IsNullOrEmpty(u)) return u;
    string host = (Environment.MachineName ?? "").ToLowerInvariant();
    if (host.Contains("min")) return "mini";
    return "main";
  }

  static string Quote(string arg) {
    var value = new StringBuilder("\"");
    int slashes = 0;
    foreach (char ch in arg) {
      if (ch == '\\') { slashes++; continue; }
      value.Append('\\', ch == '"' ? 2 * slashes + 1 : slashes);
      slashes = 0;
      value.Append(ch);
    }
    return value.Append('\\', 2 * slashes).Append('"').ToString();
  }

  public static string MountDriveO(string username, string password, bool saveOnSuccess) {
    try {
      string u = (username ?? "").Trim();
      string p = password ?? "";
      if (String.IsNullOrEmpty(u) || String.IsNullOrEmpty(p)) {
        if (!TryLoadSmbCredentials(out u, out p)) {
          return "Enter your SMB account and key to mount O:.";
        }
      }
      // Clear any stale O: mapping first so new credentials apply cleanly
      try {
        var del = Process.Start(new ProcessStartInfo("net.exe", "use O: /delete /y") {
          UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true
        });
        del.WaitForExit(5000);
      } catch { }

      string share = ShareUnc;
      if (String.IsNullOrEmpty(share)) {
        return "Configure share_unc in desktop-settings.json or BIRDEYE_SHARE_UNC before mounting O:.";
      }
      string netArgs = String.Format(@"use O: {0} {1} /user:{2} /persistent:yes", share, Quote(p), Quote(u));
      var proc = Process.Start(new ProcessStartInfo("net.exe", netArgs) {
        UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true
      });
      proc.WaitForExit(12000);
      if (proc.ExitCode == 0) {
        if (saveOnSuccess) SaveSmbCredentials(u, p);
        return "Signed in as '" + u + "' and mounted O:.";
      }
      string err = proc.StandardError.ReadToEnd().Trim();
      if (String.IsNullOrEmpty(err)) err = proc.StandardOutput.ReadToEnd().Trim();
      return "Mount failed: " + (String.IsNullOrEmpty(err) ? ("exit " + proc.ExitCode) : err);
    } catch (Exception ex) {
      return "Mount error: " + ex.Message;
    }
  }

  public static string DisconnectDriveO() {
    try {
      var proc = Process.Start(new ProcessStartInfo("net.exe", "use O: /delete /y") {
        UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true
      });
      proc.WaitForExit(8000);
      return proc.ExitCode == 0 ? "Disconnected O: drive." : "O: was already disconnected.";
    } catch (Exception ex) {
      return "Disconnect error: " + ex.Message;
    }
  }

  public static string ResolveOracleConfigPath() {
    if (File.Exists(@"O:\current\config\config.json")) return @"O:\current\config\config.json";
    string unc = Path.Combine(ShareUnc, "current", "config", "config.json");
    if (File.Exists(unc)) return unc;
    return null;
  }

  public static List<Dictionary<string, object>> DiscoverRegisteredSystems(out bool thisHostRegistered) {
    thisHostRegistered = false;
    var systems = new List<Dictionary<string, object>>();
    systems.Add(new Dictionary<string, object> {
      { "id", "oracle" }, { "hostname", "letterblack-oracle" }, { "registered", true }, { "lbe", true }, { "current", false }
    });
    string curHost = (Environment.MachineName ?? "").Trim();
    try {
      string cfgPath = ResolveOracleConfigPath();
      if (cfgPath != null) {
        var cfg = Json.Deserialize<Dictionary<string, object>>(File.ReadAllText(cfgPath, Encoding.UTF8));
        var machines = cfg != null && cfg.ContainsKey("machines") ? cfg["machines"] as System.Collections.ArrayList : null;
        if (machines != null) {
          foreach (var item in machines) {
            var m = item as Dictionary<string, object>;
            if (m == null) continue;
            string id = Convert.ToString(m.ContainsKey("id") ? m["id"] : "");
            string host = Convert.ToString(m.ContainsKey("hostname") ? m["hostname"] : id);
            bool isCur = String.Equals(host, curHost, StringComparison.OrdinalIgnoreCase)
              || String.Equals(id, curHost, StringComparison.OrdinalIgnoreCase);
            if (isCur) thisHostRegistered = true;
            systems.Add(new Dictionary<string, object> {
              { "id", id }, { "hostname", host }, { "registered", true }, { "lbe", true }, { "current", isCur }
            });
          }
        }
      }
    } catch { }
    if (!thisHostRegistered && !String.IsNullOrEmpty(curHost)) {
      systems.Add(new Dictionary<string, object> {
        { "id", curHost.ToLowerInvariant() }, { "hostname", curHost }, { "registered", false }, { "lbe", false }, { "current", true }
      });
    }
    return systems;
  }

  public static List<Dictionary<string, string>> DiscoverLocalDrives() {
    var list = new List<Dictionary<string, string>>();
    try {
      foreach (var d in DriveInfo.GetDrives()) {
        if (!d.IsReady || d.DriveType != DriveType.Fixed) continue;
        long freeGb = d.AvailableFreeSpace / (1024L * 1024L * 1024L);
        string lbl = String.IsNullOrWhiteSpace(d.VolumeLabel) ? "Local" : d.VolumeLabel.Trim();
        list.Add(new Dictionary<string, string> {
          { "root", d.Name },
          { "label", d.Name.TrimEnd('\\') + " · " + lbl + " (" + freeGb + " GB free)" }
        });
      }
    } catch { }
    return list;
  }

  public static string RegisterCurrentMachine() {
    try {
      string cfgPath = ResolveOracleConfigPath();
      if (cfgPath == null) return "Mount O: first to register this machine in Oracle config.json.";
      var cfg = Json.Deserialize<Dictionary<string, object>>(File.ReadAllText(cfgPath, Encoding.UTF8));
      if (cfg == null) return "Could not read Oracle config.json.";
      var machines = cfg.ContainsKey("machines") ? cfg["machines"] as System.Collections.ArrayList : null;
      if (machines == null) { machines = new System.Collections.ArrayList(); cfg["machines"] = machines; }
      string host = (Environment.MachineName ?? "windows-host").Trim();
      string id = host.ToLowerInvariant().Replace(" ", "-");
      foreach (var item in machines) {
        var m = item as Dictionary<string, object>;
        if (m != null && String.Equals(Convert.ToString(m.ContainsKey("hostname") ? m["hostname"] : ""), host, StringComparison.OrdinalIgnoreCase)) {
          return "Machine '" + host + "' is already registered.";
        }
      }
      machines.Add(new Dictionary<string, object> {
        { "id", id },
        { "hostname", host },
        { "os", "Windows" },
        { "aliases", new[] { id, host } },
        { "users", new[] { Environment.UserName } }
      });
      string tmp = cfgPath + ".tmp";
      File.WriteAllText(tmp, Json.Serialize(cfg), new UTF8Encoding(false));
      File.Replace(tmp, cfgPath, null);
      return "Registered '" + host + "' in BirdEye (LBE governance enabled).";
    } catch (Exception ex) {
      return "Registration failed: " + ex.Message;
    }
  }

  static bool IsValidMachineId(string id) {
    if (String.IsNullOrWhiteSpace(id) || id.Length > 32) return false;
    foreach (char c in id) {
      if (!(char.IsLetterOrDigit(c) || c == '-' || c == '_')) return false;
    }
    return true;
  }

  static bool RunOracleBridge(string args, int timeoutMs, out string stdout, out string error) {
    stdout = "";
    error = "";
    try {
      string root = OracleInstallRoot;
      string sshCmd = OracleSshHost + " \"" + root + "/.venv/bin/python " + root + "/current/tools/windows-runtime/BirdEyeDesktop/remote_policy_bridge.py " + args + "\"";
      var psi = new ProcessStartInfo("ssh.exe", sshCmd) {
        UseShellExecute = false,
        CreateNoWindow = true,
        RedirectStandardOutput = true,
        RedirectStandardError = true
      };
      using (var p = Process.Start(psi)) {
        if (p == null) { error = "Failed to start ssh.exe"; return false; }
        var sbOut = new StringBuilder();
        var sbErr = new StringBuilder();
        p.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) sbOut.AppendLine(e.Data); };
        p.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) sbErr.AppendLine(e.Data); };
        p.BeginOutputReadLine();
        p.BeginErrorReadLine();
        if (!p.WaitForExit(timeoutMs)) {
          try { p.Kill(); } catch { }
          error = "SSH timed out after " + (timeoutMs / 1000) + "s";
          return false;
        }
        p.WaitForExit();
        stdout = sbOut.ToString().Trim();
        string errText = sbErr.ToString().Trim();
        if (p.ExitCode != 0 && String.IsNullOrEmpty(stdout)) {
          error = String.IsNullOrEmpty(errText) ? ("ssh exit " + p.ExitCode) : errText;
          return false;
        }
        return true;
      }
    } catch (Exception ex) {
      error = ex.Message;
      return false;
    }
  }

  public static bool LoadRemotePolicy(
    string machineId,
    out LocalPolicyData policy,
    out List<Dictionary<string, string>> drives,
    out string error
  ) {
    policy = null;
    drives = new List<Dictionary<string, string>>();
    error = "";
    if (!IsValidMachineId(machineId)) { error = "Invalid machine id."; return false; }
    string raw;
    if (!RunOracleBridge("get " + machineId, 15000, out raw, out error)) return false;
    try {
      var obj = Json.Deserialize<Dictionary<string, object>>(raw);
      if (obj == null || !obj.ContainsKey("ok") || !Convert.ToBoolean(obj["ok"])) {
        error = (obj != null && obj.ContainsKey("error")) ? Convert.ToString(obj["error"]) : "Remote bridge failed.";
        return false;
      }
      var polRaw = Json.Serialize(obj["policy"]);
      policy = Json.Deserialize<LocalPolicyData>(polRaw) ?? new LocalPolicyData();
      if (policy.allowed_paths == null) policy.allowed_paths = new List<AllowedWorkspaceEntry>();
      if (policy.skills_paths == null) policy.skills_paths = new List<string>();
      var drvArr = obj.ContainsKey("drives") ? obj["drives"] as System.Collections.ArrayList : null;
      if (drvArr != null) {
        foreach (var item in drvArr) {
          var d = item as Dictionary<string, object>;
          if (d == null) continue;
          drives.Add(new Dictionary<string, string> {
            { "root", Convert.ToString(d.ContainsKey("root") ? d["root"] : "") },
            { "label", Convert.ToString(d.ContainsKey("label") ? d["label"] : "") }
          });
        }
      }
      return true;
    } catch (Exception ex) {
      error = "Parse error: " + ex.Message;
      return false;
    }
  }

  public static bool SaveRemotePolicy(string machineId, LocalPolicyData policy, out string error) {
    error = "";
    if (!IsValidMachineId(machineId)) { error = "Invalid machine id."; return false; }
    if (policy.allowed_paths == null) policy.allowed_paths = new List<AllowedWorkspaceEntry>();
    if (policy.skills_paths == null) policy.skills_paths = new List<string>();
    policy.schema_version = 1;
    policy.updated_at = DateTime.UtcNow.ToString("o");
    string b64 = Convert.ToBase64String(Encoding.UTF8.GetBytes(Json.Serialize(policy)));
    string raw;
    if (!RunOracleBridge("set " + machineId + " " + b64, 15000, out raw, out error)) return false;
    try {
      var obj = Json.Deserialize<Dictionary<string, object>>(raw);
      if (obj != null && obj.ContainsKey("ok") && Convert.ToBoolean(obj["ok"])) return true;
      error = (obj != null && obj.ContainsKey("error")) ? Convert.ToString(obj["error"]) : "Remote save failed.";
      return false;
    } catch (Exception ex) {
      error = "Save parse error: " + ex.Message;
      return false;
    }
  }
}
