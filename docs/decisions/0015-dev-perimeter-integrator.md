# ADR-0015 : dcr reste dans son périmètre de développement ; l'installation est déléguée à l'intégrateur

> Date : 2026-12-07 | Statut : Accepted | Chantier : séparation dev/prod
>
> **Cycle de vie** (voir ADR-0009) :
> - `Proposed` : en discussion, prêt pour review. L'ADR existe mais la décision n'est pas actée.
> - `Accepted` : validé par l'utilisateur, actif, immuable. La décision est suivie par le code.
>
> **Règle** : une ADR `Proposed` n'est pas implémentée tant qu'elle n'est pas `Accepted`.
> Une ADR `Accepted` ne se modifie pas en place — on crée une nouvelle ADR qui la supersede.

## Contexte

La séparation dev/prod de `dcr` est désormais portée par le projet
`~/Projets/Outils/integrateur` (pilote `dcr`). L'artefact stable
`~/.local/opt/dcr/venv` (enregistré au commit `9d1a552`) est celui que sert
`dcr-serve.service` sur `127.0.0.1:8766`.

Or `dcr` portait encore des responsabilités système héritées de l'amendement
CLI d'ADR-0007 : `scripts/install-skills.{sh,ps1}` créaient le wrapper
`~/.local/bin/dcr` (pointant vers le venv du checkout) et le symlink global du
skill. Le skill `dcr-conversation` contenait en outre un fallback explicite vers
`.venv/bin/dcr` du checkout. Résultat : un `dcr` « global » exécutait le code
mutable du dépôt, et le développement pouvait écrire dans la base canonique
`~/.local/share/dcr/dcr.db` (4,9 G) par simple usage de la commande par défaut.

Par ailleurs, ADR-0002 annonçait une variable `DCR_DB_PATH` que le code
n'implémentait pas.

## Decision

1. **`dcr` reste un projet de développement** : il produit le code, les tests,
   les fixtures et le contenu du skill. Il ne possède plus l'installation
   système — ni wrapper `~/.local/bin/dcr`, ni symlink global de skill, ni unité
   systemd. Ces artefacts appartiennent à l'intégrateur.
2. **`DCR_DB_PATH` est implémenté**, avec la précédence
   `--db` > `DCR_DB_PATH` > défaut stable. La résolution est centralisée dans
   `indexer.resolve_db_path()` et utilisée par `Indexer` et `SearchEngine`.
3. **Le mode développement passe par `scripts/dcr-dev`** : il exporte
   `DCR_DB_PATH=<repo>/.dcr-dev/dcr.db` si la variable n'est pas déjà définie,
   puis exécute `.venv/bin/dcr` avec les arguments reçus. Il ne s'installe pas
   globalement et `.dcr-dev/` est gitignoré.
4. **Un garde-fou non bloquant** : quand le package tourne depuis un checkout
   (`pyproject.toml` détecté au-dessus du module) et que la base par défaut est
   résolue, `resolve_db_path()` imprime un avertissement stderr une seule fois.
   L'artefact figé (site-packages) n'est pas affecté.
5. **`scripts/install-skills.sh` et `.ps1` sont supprimés.** L'installation
   globale est le travail de l'intégrateur ; un helper « dev » qui n'écrit rien
   hors du dépôt n'a pas de cas d'usage et recréerait l'ambiguïté.
6. **Le skill `dcr-conversation` ne retombe plus sur le checkout** : si `dcr`
   est absent du PATH, le skill s'arrête et renvoie à l'intégrateur.
7. **`integration.json` déclare le contrat d'intégration** (faits, pas procédure
   machine) : CLI, entrypoint dev, lanceur, base canonique, base dev, service,
   commande, santé, test, build, politique de schéma.

Cette décision **supersède l'amendement CLI d'ADR-0007** (distribution
« skill + companion CLI » via `install-skills.{sh,ps1}`). ADR-0007 reste
l'historique de la décision de l'époque et n'est pas réécrite.

## Rationale

- **Une seule vérité par domaine** : le code appartient au projet, l'installation
  à l'intégrateur. Le wrapper qui exécute le checkout était la faille centrale —
  il rendait la « version globale » indistinguable du développement.
- **La base canonique est une donnée durable, pas un bac à sable** : elle sert
  le service stable et les recherches réelles. Le launcher dev la protège sans
  supprimer la capacité de l'ouvrir explicitement (`--db`, `DCR_DB_PATH`).
- **Supprimer plutôt que réduire `install-skills`** : un script « qui n'écrit
  rien hors du dépôt » n'a aucun consommateur. Le garder, c'est maintenir une
  porte dérobée documentaire vers l'ancien modèle.
- **Le garde-fou est un warning, pas un refus** : le prompt d'origine ne
  demandait qu'une convention. Un refus dur casserait des usages légitimes
  (lecture explicite de la base canonique depuis le checkout) et le warning
  suffit à rendre l'accident visible.
- **Pas de `PRAGMA user_version` dans ce chantier** : le versionnage de schéma
  est un micro-chantier séparé (déjà au backlog de `progress.md`). On documente
  l'existant honnêtement plutôt que d'inventer une politique.

## Consequences

**Positives** :
- Le développement ne touche plus la base canonique par défaut.
- Le wrapper global et le service ne sont plus couplés au code mutable.
- `DCR_DB_PATH` existe réellement (la doc d'ADR-0002 cesse de mentir).
- L'intégrateur dispose d'un contrat déclaré (`integration.json`) au lieu de
  deviner.

**Negatives** :
- Une étape manuelle de plus pour les nouveaux venus : `scripts/dcr-dev` au lieu
  de `.venv/bin/dcr`.
- Le warning stderr peut surprendre lors d'un premier lancement depuis un
  checkout.

**Risques** :
- La garde reste sociale dans le cas `dcr` global pointant encore vers le
  checkout (écart connu, corrigé par l'intégrateur à l'étape `activer`).
- Un `.dcr-dev/dcr.db` peut grossir et être oublié — il est gitignoré mais pas
  purgé automatiquement.

## Alternatives considerees

1. **Réduire `install-skills.{sh,ps1}` à un helper dev** — rejeté : aucun cas
   d'usage, et l'ambiguïté sur le propriétaire de l'installation subsiste.
2. **Refuser d'utiliser la base canonique depuis un checkout** — rejeté : trop
   intrusif ; la lecture explicite (`--db`, `DCR_DB_PATH`) doit rester possible.
3. **Introduire `PRAGMA user_version` maintenant** — rejeté pour ce chantier :
   hors scope, et le premier lancement toucherait la base canonique. Le backlog
   le porte déjà.
4. **Supprimer le wrapper `~/.local/bin/dcr` existant** — rejeté : il appartient
   désormais à l'intégrateur, et `dcr` ne doit pas arracher ce qu'il ne possède
   plus.

## References

- Conversation `goofy-kingfisher` (dcr id 1223) — décision et prompt d'exécution
- Conversation `superviseur` (dcr id 1121) — construction de l'artefact figé et
  de l'unité `dcr-serve.service`
- ADR-0002 — SQLite + FTS5 (annonçait `DCR_DB_PATH`)
- ADR-0007 — distribution du skill par symlinks (amendement CLI superseded)
- `~/Projets/Outils/integrateur` — propriétaire de l'installation
- `integration.json` — contrat d'intégration déclaré
