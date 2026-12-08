---
name: dcr-conversation
description: Retrieve and inject past conversation context from the dcr archive. Search by keyword, project, or source type, then inject a summary or full export into the current conversation. Use when the user says "@conversation", "cherche dans mes conversations", "qu'est-ce que j'ai dit sur", "retrouve la conversation sur", or references a past discussion by topic.
---

# @conversation — DCR Conversation Retrieval

## Objectif

Permettre à Devin de **retrouver et injecter du contexte** depuis l'archive permanente des conversations (`dcr`). L'archive contient **toutes** les conversations Cascade (`.pb`) et Devin Local (`sessions.db`) — y compris celles supprimées par Windsurf/Devin Desktop.

## Quand utiliser ce skill

- L'utilisateur écrit `@conversation: <sujet>` ou `@conversation` dans son prompt
- L'utilisateur dit "qu'est-ce que j'ai dit sur X dans une conversation précédente ?"
- L'utilisateur dit "retrouve la conversation où on a parlé de Y"
- L'utilisateur dit "cherche dans mes conversations passées"
- L'utilisateur référence une discussion passée par sujet ou mot-clé
- L'utilisateur veut comparer une décision actuelle avec un contexte passé

## Ce que ce skill N'EST PAS

- ❌ Ce skill **n'est pas** `@cascade-self-config` — il ne modifie pas la configuration
- ❌ Ce skill **n'est pas** un outil de résumé de la conversation courante
- ❌ Ce skill **ne crée pas** de nouvelles conversations — il récupère du contexte passé
- ✅ Ce skill **recherche** dans l'archive et **injecte** un résumé ou export dans le contexte courant

## Procédure

### Étape 0 : Vérifier que `dcr` est disponible

Ce skill pilote le CLI `dcr`. L'installation globale du CLI (wrapper, symlink du skill) appartient à l'**intégrateur** — le repo `devin-conversations-retriever` ne l'installe plus (ADR-0015). Vérifier avant la première commande :

```bash
command -v dcr >/dev/null 2>&1 && echo OK || echo MISSING
```

- **Si OK** → continuer avec les commandes `dcr ...` ci-dessous.
- **Si MISSING** → s'arrêter et dire à l'utilisateur que l'installation du CLI stable appartient à l'intégrateur. **Ne jamais** utiliser le binaire du checkout (`<repo>/.venv/bin/dcr`) comme fallback global — c'est exactement la séparation dev/prod que l'ADR-0015 interdit. **Ne jamais lancer `find /` pour localiser le binaire** — c'est lent, bruyant, et sans effet : si `dcr` n'est pas sur le PATH, c'est un problème d'installation, pas de localisation.

### Étape 1 : Identifier la requête

Quand l'utilisateur écrit `@conversation: <sujet>` ou demande de retrouver une conversation :

1. Extraire le **sujet/mots-clés** de la requête
2. Si l'utilisateur donne un **ID numérique** ou **UUID** → aller directement à l'étape 3 (show/export)

### Étape 2 : Rechercher avec `dcr search`

```bash
# Recherche simple par mots-clés
dcr search "mots-clés extraits"

# Recherche filtrée par projet
dcr search "mots-clés" -p /home/julien/Sources/mon-projet

# Recherche filtrée par source (cascade ou devin_local)
dcr search "mots-clés" --source-type devin_local

# Recherche dans une table spéciale (tool_calls, checkpoints, rounds)
dcr search "file_path" -s tool_calls
```

**Note** : l'auto-sync avant chaque commande est quasi instantané (<1s en pratique avec les sources `devin_local` SQLite incrementales). Ne pas utiliser `--no-sync` sauf cas très particulier — la fraîcheur de l'archive prime sur le gain de temps négligeable.

### Étape 3 : Récupérer le détail

Une fois la conversation identifiée (par son ID numérique dans la liste de résultats) :

```bash
# Export en mode dialogue (DÉFAUT pour stdout) — prompts user + réponses assistant seulement
# Pas de thinking, pas de tool calls, pas de checkpoints. Compact, adapté au contexte.
dcr export <ID>

# Export audit — steps détaillées (thinking + tool_calls + résultats) mais seulement le dernier checkpoint
# À privilégier pour analyser une procédure sans le bruit O(N²) des checkpoints intermédiaires
dcr export <ID> --mode audit

# Export summary — métadonnées + structure + dernier checkpoint seulement (aucune step/round)
dcr export <ID> --mode summary

# Export complet (toutes les steps + tous les checkpoints) — explicite car le défaut stdout est dialogue
dcr export <ID> --mode full

# Export complet vers fichier (le défaut -o est full)
dcr export <ID> -o /tmp/conv.md

# Export avec branches latérales (regenerations, prompts édités)
dcr export <ID> --full-tree

# Aperçu rapide terminal (main chain only, 20 steps)
dcr show <ID>
```

### Étape 4 : Injecter le contexte

Selon la demande de l'utilisateur :

- **Résumé court** : injecter le titre + les 3-5 premiers résultats de `dcr search` (snippets)
- **Vue méta rapide** : injecter le `dcr export <ID> --mode summary` (métadonnées, structure, dernier checkpoint)
- **Reprendre le travail / comparer** : injecter le `dcr export <ID>` (mode dialogue par défaut — prompts et réponses uniquement)
- **Analyser / auditer une procédure** : injecter le `dcr export <ID> --mode audit` (thinking + tool_calls + résultats, dernier checkpoint seulement)
- **Exhaustivité archivistique ou petit export** : utiliser `dcr export <ID> --mode full` (toutes les steps + tous les checkpoints)
- **Conversation spécifique (aperçu)** : injecter le `dcr show <ID>` (aperçu terminal structuré)

**Choix du mode d'export** (ADR-0009) :

| Besoin | Mode | Commande |
|---|---|---|
| Reprendre le travail, comparer, retrouver le fil | `dialogue` (défaut stdout) | `dcr export <ID>` |
| Vue méta rapide, état final, dernier checkpoint | `summary` | `dcr export <ID> --mode summary` |
| Analyser, auditer, debugger une procédure | `audit` | `dcr export <ID> --mode audit` |
| Exhaustivité complète (petites conversations, archive brute) | `full` | `dcr export <ID> --mode full` |
| Exporter pour traitement externe (fichier) | `full` (défaut -o) | `dcr export <ID> -o file.md` |

`--full-tree` s'applique aux modes qui rendent des steps (`dialogue`, `audit`, `full`) ; `summary` ne rend ni steps ni branches. Un export `full` vers stdout de plus de 100 steps main-chain émet un warning stderr avec sa taille — préférer `dialogue`, `audit` ou `-o`.

**Format d'injection** :

```
<retrieved_conversation>
**Source**: dcr archive — conversation "<title>" (ID: <id>, source: <cascade|devin_local>)
**Date**: <created_at>
**Project**: <project_path>

<contenu récupéré — résumé ou export>
</retrieved_conversation>
```

## Commandes `dcr` disponibles

| Commande | Usage | Quand l'utiliser |
|---|---|---|
| `dcr search "<query>"` | Recherche full-text FTS5 | Étape 2 — trouver par mots-clés |
| `dcr search "<query>" -p <path>` | Filtrer par projet | Étape 2 — restreindre à un projet |
| `dcr search "<query>" --source-type <src>` | Filtrer par source | Étape 2 — cascade vs devin_local |
| `dcr search "<query>" -s <table>` | Filtrer par table | Étape 2 — tool_calls, checkpoints, rounds |
| `dcr list -l <N>` | Lister les N plus récentes | Voir les conversations récentes |
| `dcr list --source-type devin_local` | Lister par source | Filtrer par source |
| `dcr show <ID>` | Aperçu d'une conversation | Étape 3 — aperçu rapide |
| `dcr show <ID> --full-tree` | Toutes les steps (branches) | Étape 3 — voir les regenerations |
| `dcr export <ID>` | Export dialogue (défaut stdout) — user + assistant | Étape 3 — reprendre, comparer |
| `dcr export <ID> --mode summary` | Métadonnées + structure + dernier checkpoint | Étape 3 — vue méta rapide |
| `dcr export <ID> --mode audit` | Steps détaillées + dernier checkpoint seulement | Étape 3 — analyser, auditer |
| `dcr export <ID> --mode full` | Export complet — toutes steps + tous checkpoints | Étape 3 — exhaustivité/archivage |
| `dcr export <ID> -o file.md` | Export complet vers fichier (défaut -o = full) | Étape 3 — traitement externe |
| `dcr export <ID> --full-tree` | Export avec branches latérales | Étape 3 — tout inclure dans un mode à steps |
| `dcr status` | Stats de l'archive | Vérifier l'état de l'archive |

## IDs : ce qu'il faut savoir

- `dcr` utilise des **IDs numériques** (1, 2, 3...) pour `show` et `export`
- Les UUIDs Cascade (format `586311a4-...`) fonctionnent aussi avec `show`/`export`
- Les slugs Devin Local (format `apple-pomelo`) fonctionnent aussi
- **Ne pas confondre** les IDs numériques `dcr` avec les identifiants internes des sources ; `trajectory_search` était un outil Cascade EOL et ne doit plus être utilisé

## Limites

- L'archive `dcr` est à `~/.local/share/dcr/dcr.db` — elle est **permanente** (les conversations supprimées restent)
- Les conversations Cascade (`.pb`) n'ont pas de `thinking`/`tool_calls` (enrichissement annulé — Phase 1B)
- Les conversations Devin Local ont `thinking` et `tool_calls` (capturés en Phase 1A)
- `--full-tree` peut générer beaucoup de contenu (branches latérales) — utiliser avec parcimonie dans le contexte
- `--mode full` peut être très volumineux à cause des checkpoints intermédiaires ; pour un audit de procédure, préférer `--mode audit` qui conserve les steps détaillées mais ne garde que le dernier checkpoint

## Exemples

### Exemple 1 : "Qu'est-ce que j'ai dit sur les ADR ?"

```bash
dcr search "ADR architecture decision"
```

→ Injecter les 3-5 meilleurs résultats avec snippets.

### Exemple 2 : "@conversation: validation phase projet"

```bash
dcr search "validation phase projet"
# → trouve ID 313
dcr show 313 --steps 10
```

→ Injecter l'aperçu de la conversation 313.

### Exemple 3 : "Retrouve la conversation où j'ai utilisé l'outil read sur le fichier progress.md"

```bash
dcr search "progress.md" -s tool_calls
```

→ Cherche dans les arguments des tool_calls.

### Exemple 4 : "Montre-moi toutes mes conversations sur le projet devin-conversations-retriever"

```bash
dcr list -p /home/julien/Projets/Outils/devin-conversations-retriever -l 20
```

→ Liste les 20 conversations les plus récentes sur ce projet.
