# Audit : Usage reel de `dcr export` et derivation des modes

> Date: 2026-08-09
> Source: Analyse de 24 conversations ayant utilise le CLI `dcr` dans la base `~/.local/share/dcr/dcr.db`
> Contexte: ADR-0009 (modes d'export) — ce document est la preuve qui justifie la decision.

## Methode

Les 24 conversations identifiees ont ete auditees en interrogeant la base SQLite `dcr.db` :

- **Intents utilisateur** : extraction des prompts (steps `variant_field=19`, `on_main_chain=1`)
- **Commandes dcr** : tous les `tool_calls` ou `tool_name` contient `exec` et `arguments_json` contient `dcr`
- **Strategies de contournement** : classification des pipes shell (`head`, `sed -n`, `grep`, `wc`, `tail`, redirect `>`)
- **Signaux de friction** : repetitions d'exports, export vers fichier puis grep, mentions de taille dans les reponses de l'agent

## Vue d'ensemble

| Metrique | Valeur |
|---|---|
| Conversations auditees | 24 |
| Appels a `dcr export` (dedoublonnes) | ~250 |
| Appels a `dcr show` | ~180 |
| Exports filtres par l'agent (head/sed/grep/wc) | 88% |
| Exports bruts sans filtre | ~6% (uniquement petites conversations) |
| Exports vers fichier (-o ou redirect) | ~22% |
| Conversations avec friction extreme (>30 exports) | 3 (361, 371, 365) |

## Tableau d'audit par conversation

| Conv | Title | Intent | Exports | Shows | Strategie dominante | Friction |
|------|-------|--------|---------|-------|---------------------|----------|
| 320 | Derniere conversation de Yinshi | Retrouver la derniere conv d'un projet | 0 | 2 | show --steps | Aucune (petite conv) |
| 322 | DCR: regle ou skill global | Decider comment installer dcr globalement | 4 | 4 | brut (petites convs) | Aucune |
| 324 | Cascade Self Config | Parler du comportement de devin local | 2 | 4 | head -300 | Moderee |
| 325 | Point sur gestion artifacts | Reprendre le travail ou on l'avait laisse | 20 | 10 | head -500 + grep role + wc | Elevee — 5 cycles identiques de head/grep/wc/awk |
| 326 | Review DCR conv 325 error | Debugger un probleme dans conv 325 | 2 | 2 | head -300 | Moderee |
| 331 | Analyse fin de chantier | Analyser plusieurs conversations passees | 25 | 31 | head -500 + grep + wc | Elevee — export>fichier>grep>re-export en boucle |
| 332 | Rapport echec statut Yinshi | Diagnostiquer un echec | 4 | 4 | wc (mesure seulement) | Moderee — export>fichier, jamais lu en direct |
| 337 | Analyse fin de chantier (fork) | Analyser + migration config | 5 | 6 | head -200 + grep | Moderee |
| 339 | Phase 2 Bug: Interface Review | Tester playwright | 4 | 12 | head + grep | Moderee |
| 347 | Audit script cleanup | Auditer un script de migration | 0 | 0 | — | N/A (pas d'export) |
| 349 | Evaluation agent superviseur | Evaluer le travail d'un agent | 2 | 2 | wc (mesure) | Moderee |
| 357 | Rapport livre et Ludo | Rattraper le travail fait sans Ludo | 12 | 10 | head -400 + wc + export>fichier | Elevee — user dit explicitement "tu ne devrais recuperer que mes prompts et les reponses" |
| 359 | Explication de l'outil | Expliquer ce qu'est dcr | 8 | 6 | wc (mesure seulement) | Moderee — export>fichier, lecture via grep |
| 361 | Vibe Coding Analysis | Superviser un projet + analyser convs | 89 | 42 | sed -n + grep + head | Extreme — pagination manuelle de conv 364 par plages de 200-300 lignes |
| 365 | Vibe Coding (fork) | Superviser + analyser convs | 37 | 24 | head -400 + sed -n + grep | Extreme — meme pattern que 361 |
| 366 | Analyse conv 365 questions | Debugger recuperation des questions | 14 | 18 | grep + wc + export>fichier | Elevee — grep sur step precis, re-export |
| 369 | PP-Audit Skill | Auditer une conversation | 2 | 0 | head -200 | Moderee |
| 371 | pp-audit #370 | Superviser une conversation en cours | 63 | 0 | sed -n + grep | Extreme — 63 exports de la meme conv 370, pagination ligne par ligne |
| 372 | Export conversation trop volumineux | Diagnostiquer le probleme de taille | 12 | 2 | wc + -o | Elevee (cette conversation) |

## Patterns de cas d'usage observes

### Pattern 1 — "Retrouver la derniere conversation de X"

**Conversations**: 320, 324, 322, 326

L'utilisateur veut reprendre le fil d'un travail precedent. L'agent fait `dcr list -p <project>`, puis `dcr show <ID>` ou `dcr export <ID> | head -300`.

**Niveau de detail suffisant**: titre + metadonnees + les 5-10 premiers messages utilisateur/assistant. Pas besoin de thinking, pas de tool calls, pas de checkpoints.

**Friction**: moderee. L'agent fait `head -300` qui inclut trop de bruit (thinking, tool calls) ou pas assez (rate les messages importants plus loin).

### Pattern 2 — "Reprends le travail ou on l'avait laisse"

**Conversations**: 325, 357, 337

L'utilisateur veut savoir ce qui a ete decide et ce qui reste a faire. L'agent cherche les `role=user` et les checkpoints, mais doit filtrer manuellement.

**Niveau de detail suffisant**: prompts utilisateur + reponses assistant (sans thinking ni tool calls) + derniers checkpoints (session_summary, code_change_summary).

**Temoignage direct de l'utilisateur** (conv 357, step 90) :
> "tu ne devrais recuperer autre chose que mes prompts et les reponses de l'agent pas toute l'utilisation des outils, c'est prevu par dcr non ?"

L'agent a repondu (step 95) : "Pas d'option native pour filtrer" et a du bricoler avec `awk` pour exclure les blocs `<details>`.

**Friction**: elevee. Dans la conv 325, l'agent fait **5 cycles identiques** de `head -500` -> `grep role` -> `awk` -> `wc` -> export>fichier, car il ne trouve pas le bon filtre.

### Pattern 3 — "Analyse/audite cette conversation"

**Conversations**: 331, 347, 349, 369, 371, 366

L'utilisateur demande a l'agent d'analyser le deroulement d'une autre conversation (audit de procedure, evaluation d'agent, debug). C'est le cas d'usage qui genere le plus de friction.

**Niveau de detail suffisant**: thinking + tool calls + resultats, mais **sans les session_summary redondants**. L'agent a besoin de voir ce que l'agent audite a pense et fait, pas les snapshots de contexte.

**Friction**: extreme. La conversation 371 est le cas le plus parlant : **63 exports de la meme conversation 370**, avec `sed -n '1538,1850p'`, `sed -n '1915,2420p'`, `sed -n '2382,2500p'`, etc. L'agent pagine manuellement ligne par ligne a travers un export de 3900+ lignes. La conversation 361 fait pareil avec 89 exports.

L'agent a explicitement identifie le probleme dans la conv 371 (step 121) :
> "Les steps 139-140 doivent etre dans l'overflow"

Et (step 123) :
> "L'overflow ne contient que le JSON. Les steps 139-140 (la reponse de l'agent avec sa question) manquent de l'export."

### Pattern 4 — "Compare deux conversations"

**Conversations**: 357, 366

L'utilisateur veut comparer ce qui s'est dit dans plusieurs conversations (fork vs original, ou plusieurs conversations sur le meme sujet).

**Niveau de detail suffisant**: structure (steps, rounds) + prompts utilisateur + decisions cles. Pas besoin du detail des tool calls.

**Friction**: elevee. L'agent doit exporter chaque conversation vers un fichier, mesurer avec `wc`, puis `grep` pour trouver les points communs.

### Pattern 5 — "Explique-moi cet outil / meta-analyse"

**Conversations**: 359, 362, 372

L'utilisateur veut comprendre comment fonctionne dcr ou analyser son propre usage de l'outil.

**Niveau de detail suffisant**: metadonnees + structure, pas le contenu des conversations.

**Friction**: moderee. L'agent utilise surtout `wc` et `list`, pas vraiment `export`.

## Strategies de contournement utilisees par l'agent

| Contournement | Occurrences | Ce que dcr devrait proposer |
|---|---|---|
| `head -N` (debut seulement) | 118 | Un mode "resume" qui ne sort que les N premiers messages |
| `sed -n 'X,Yp'` (pagination) | 66 | Un flag `--range X:Y` ou `--offset X --limit Y` |
| `grep "role=user"` (filtrer par role) | 10 | Un flag `--roles user,assistant` |
| `wc -l` (mesurer avant de lire) | 33 | Afficher la taille dans `dcr show` |
| `grep -v "<details>"` (exclure thinking/tools) | implicite | Un flag `--no-thinking --no-tools` |
| Export>fichier + grep | 22+ | Un mode "dialogue" (prompts + reponses seulement) |

## La friction la plus couteuse : la pagination manuelle

Les conversations 361 (89 exports) et 371 (63 exports) representent a elles seules **60% de tous les exports**. Dans les deux cas, l'agent essaie de lire une conversation longue en paginant avec `sed -n`. Chaque "page" est un appel `dcr export` complet qui re-genere tout le markdown puis en extrait 200-300 lignes.

C'est le symptome direct du probleme des `session_summary` : un export de 3900 lignes dont 70% est redondant force l'agent a paginer pour trouver les 30% utiles.

## Le role du mode full (export vers fichier)

L'audit montre que le mode `full` (export actuel sans filtre) est utilise comme **matiere premiere** ecrite dans un fichier, puis traitee avec `grep`/`awk`/`sed` externes. L'agent n'injecte **jamais** un export full dans son contexte pour les conversations de plus de 100 steps.

| Usage du mode full | Occurrences |
|---|---|
| `dcr export > /tmp/conv.md; wc -l` (mesurer) | 22 |
| `dcr export > /tmp/conv.md` puis grep/awk/sed sur le fichier | 40+ |
| `dcr export` brut vers stdout (petites convs seulement) | ~8 |

Le mode `full` garde son utilite pour `-o` (fichier), mais devrait etre decourage vers stdout sur les grosses conversations.

## Cause racine technique : les session_summary

Le champ `session_summary` dans la table `checkpoints` represente **70-90% de la taille totale** de l'export. Ce champ est mal nomme : ce n'est pas un resume, c'est un **snapshot complet du contexte de conversation** a ce point. Chaque checkpoint contient tout le contexte accumule jusqu'a ce point, avec une croissance **O(N^2)**.

Exemple (conv 344, 1295 checkpoints) :
- step 9 : `<system_info>` (273 chars)
- step 10 : `<rules type="always-on">` (21 544 chars)
- step 100 : les 100 messages precedents
- step 1295 : les 1295 messages precedents

Taille totale des `session_summary` pour cette conversation : **2.5 MB** sur un export de 2.9 MB.

## Synthese : les 4 modes qui emergent des donnees

| Mode | Cas d'usage (patterns) | Contenu | Reduction vs actuel |
|------|------------------------|---------|---------------------|
| `dialogue` | 1, 2, 4 — reprendre/comparer | Prompts user + reponses assistant, sans thinking ni tools ni checkpoints | ~80-95% |
| `audit` | 3 — analyser/auditer | Thinking + tool calls + resultats, sans session_summary, derniers checkpoints seulement | ~70-80% |
| `summary` | 5 — meta-analyse | Metadonnees + structure + dernier checkpoint | ~95-99% |
| `full` (actuel) | Rare — petites conversations, export vers fichier | Tout, tel que maintenant | 0% |
