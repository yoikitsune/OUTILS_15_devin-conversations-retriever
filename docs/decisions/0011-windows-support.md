# ADR-0011 : Support Windows — chemins plateforme-aware + encodage UTF-8

> Date : 2026-09-05 | Statut : Accepted
>
> Accepté le 2026-09-05 (validation empirique complète sur Windows 11).
>
> **Cycle de vie** (voir ADR-0009) :
> - `Accepted` : validé par l'utilisateur, actif, immuable. La décision est suivie par le code.

## Contexte

DCR a été développé et testé exclusivement sous Linux. Le `progress.md`
contenait un TODO explicite : « Windows empirical test (ADR-0007) — run
`scripts/install-skills.ps1` on a Windows machine and verify `devin skills
list` detects the skill through the junction ».

La validation empirique sur Windows 11 (2026-09-05) a révélé **3 bugs
bloquants** qui empêchaient l'outil de fonctionner :

1. **Chemins hardcodés Linux** — `DEFAULT_DEVIN_LOCAL_DB` et `DEFAULT_DB_PATH`
   utilisaient `Path.home() / ".local" / "share" / ...`. Sous Windows,
   Devin Desktop stocke `sessions.db` dans `%APPDATA%\devin\cli\` (pas
   `~/.local/share/devin/cli/`). Conséquence : `dcr sync` trouvait 0
   conversation.

2. **Encodage console cp1252** — la console Windows utilise cp1252 par
   défaut, qui ne supporte pas les caractères Unicode utilisés dans le CLI
   (`✓` U+2713, `⚠` U+26A0, `—` U+2014). `dcr status` crashait avec
   `UnicodeEncodeError: 'charmap' codec can't encode character '\u2713'`.

3. **`install-skills.ps1` illisible** — PowerShell 5.x lit les fichiers
   sans BOM en cp1252, corrompant les `—` (em dash) dans le script →
   erreurs de parsing (`Jeton inattendu`).

## Decision

### D1 — Chemins par défaut plateforme-aware

Utiliser `sys.platform == "win32"` pour sélectionner les chemins par défaut :

| Constante | Linux/macOS | Windows |
|---|---|---|
| `DEFAULT_DEVIN_LOCAL_DB` | `~/.local/share/devin/cli/sessions.db` | `%APPDATA%\devin\cli\sessions.db` |
| `DEFAULT_DB_PATH` | `~/.local/share/dcr/dcr.db` | `%LOCALAPPDATA%\dcr\dcr.db` |
| `DEFAULT_CASCADE_DIR` | `~/.codeium/windsurf/cascade` | `%USERPROFILE%\.codeium\windsurf\cascade` (inchangé — `Path.home()` fonctionne) |

**Pourquoi `%APPDATA%` pour Devin Local ?** Validation empirique : la base
réelle est à `C:\Users\arksh\AppData\Roaming\devin\cli\sessions.db` (15 MB,
modifiée aujourd'hui). `%LOCALAPPDATA%\devin\cli\` n'existe pas.

**Pourquoi `%LOCALAPPDATA%` pour la DB DCR ?** Convention Windows — les
données d'application locales (non-roaming) vont dans `%LOCALAPPDATA%`.
`~/.local/share/` est la convention XDG Linux, `%LOCALAPPDATA%` est
l'équivalent Windows.

### D2 — Encodage UTF-8 forcé dans le CLI

Au démarrage de `main()` dans `cli.py`, forcer l'UTF-8 sur `sys.stdout` et
`sys.stderr` via `stream.reconfigure(encoding="utf-8")` (Windows uniquement,
guard `sys.platform == "win32"`).

**Alternatives rejetées :**
- Remplacer les caractères Unicode par des équivalents ASCII (`[OK]`, `[!]`,
  `-`) : dégrade la lisibilité sur Linux/macOS pour un problème purement
  Windows.
- `chcp 65001` (UTF-8 code page) : nécessite un appel système externe,
  change l'état global du terminal, peut casser d'autres programmes.
- `PYTHONIOENCODING=utf-8` : variable d'environnement, fragile (dépend du
  shell, pas du programme).

### D3 — BOM UTF-8 sur `install-skills.ps1`

Ajouter un BOM UTF-8 (`\xEF\xBB\xBF`) en tête du fichier
`scripts/install-skills.ps1`. PowerShell 5.x détecte l'encodage via le BOM ;
sans BOM, il lit en cp1252 et corrompt les caractères non-ASCII.

**Note :** PowerShell 7+ (`pwsh`) lit l'UTF-8 sans BOM par défaut, mais
`pwsh` n'est pas installé par défaut sur Windows 11. Le BOM assure la
compatibilité avec PowerShell 5.x (livré avec Windows).

## Conséquences

- **Aucun impact Linux/macOS** — les chemins Linux sont inchangés (branche
  `else` du `if sys.platform == "win32"`), l'encodage UTF-8 n'est forcé que
  sous Windows.
- **255 tests passent** sous Windows (12 skipés — tests nécessitant des
  données Linux réelles). Les 267 tests Linux restent inchangés.
- **`install-skills.ps1` validé empiriquement** — junction créée, skill
  détecté par Devin (visible dans `available_skills`), wrapper `dcr.cmd`
  fonctionnel depuis n'importe quel répertoire.
- Le TODO « Windows empirical test » dans `progress.md` est résolu.
