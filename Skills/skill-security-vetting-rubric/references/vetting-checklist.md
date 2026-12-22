# Expanded Vetting Checklist — skill-security-vetting-rubric

## 1. Enumerate directory tree before import
- [ ] Read every file in the skill directory tree, not only SKILL.md
- [ ] Flag any binary files (.exe, .dll, .so, .pyc, etc.)
- [ ] Flag any compiled packages (node_modules, .whl, .gem, etc.)
- [ ] Flag hidden files (starting with .)
- [ ] Flag symlinks
- [ ] Flag reference chains deeper than one level

## 2. Audit frontmatter allowed-tools
- [ ] Reject bare Bash (unscoped)
- [ ] Reject overly broad wildcards (e.g., Bash(*))
- [ ] Require scoped patterns matching minimum task need (e.g., Bash(npm:*))
- [ ] Confirm skills never grant execution authority (LET-63)

## 3. Screen for prompt injection and authority escalation
Reject any SKILL.md or referenced Markdown that directs agents to:
- [ ] Bypass receipts
- [ ] Disable guards or safety checks
- [ ] Access credentials, tokens, or secrets
- [ ] Exfiltrate data
- [ ] Run destructive git history-rewriting commands (documented unsafe in LET-98 for NanoBanana_CEP)

## 4. Normalize naming
- [ ] Directory name matches SKILL.md name field
- [ ] Lowercase hyphenated identifier
- [ ] 1–64 characters
- [ ] Avoid Windows/Linux case-sensitivity collisions

## 5. Record provenance
- [ ] Source URL or repository
- [ ] Version or commit SHA
- [ ] License
- [ ] Observed date
- [ ] SHA-256 hash of SKILL.md and all bundled files

## Decision Taxonomy

| Decision | When to Apply |
|----------|---------------|
| ACCEPT | Passes all checks; substantive procedural content (>200 tokens trigger + body) |
| REJECT | Fails security check; generic wrapper (<200 tokens, "research best practices" only); single-paper/blog summary stub |
| DEFER | Active owner hold (e.g., Browser Agent LET-140); missing live host validation |
| EXPERIMENTAL | Single-source technical claim (e.g., ~450 ms flush from one open-source bridge) |

## Mandatory Under

- LET-63 (skills never grant execution authority)
- LET-152 SEC-01 through SEC-09 (isolation, redaction, external-path enforcement, process containment)
- LET-74 (BirdEye server-side agent gate and unforgeable receipts)
