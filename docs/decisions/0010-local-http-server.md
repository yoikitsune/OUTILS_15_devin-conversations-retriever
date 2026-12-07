# ADR-0010 : Serveur HTTP local pour overview interactif

> Date : 2026-08-18 | Statut : Accepted | Chantier : dcr-serve
>
> Accepté le 2026-08-18 (validation du plan par l'utilisateur).
>
> **Cycle de vie** (voir ADR-0009) :
> - `Proposed` : en discussion, prêt pour review. L'ADR existe mais la décision n'est pas actée.
> - `Accepted` : validé par l'utilisateur, actif, immuable. La décision est suivie par le code.
>
> **Règle** : une ADR `Proposed` n'est pas implémentée tant qu'elle n'est pas `Accepted`.
> Une ADR `Accepted` ne se modifie pas en place — on crée une nouvelle ADR qui la supersede.

## Contexte

`dcr html` génère un fichier HTML statique (`conversations.html`) — pas de
mécanisme de refresh. L'utilisateur veut rafraîchir le tableau sans relancer la
commande + recharger le navigateur, et ouvrir un panneau latéral au clic sur
une ligne. Cela nécessite un serveur capable de répondre à des requêtes
dynamiques (refresh, détail conversation).

ADR-0004 a rejeté le MCP server — mais pour une raison différente : le MCP
sert la consommation par un agent IA avec coût token permanent pour un usage
occasionnel. Ici le besoin est la consommation visuelle humaine via navigateur,
sans aucun coût token. Les deux décisions sont compatibles : CLI pour les
agents (ADR-0004), serveur HTTP local pour l'humain (cette ADR).

## Decision

Ajouter une commande `dcr serve` qui lance un serveur HTTP local utilisant
exclusivement la stdlib Python (`http.server.ThreadingHTTPServer` +
`BaseHTTPRequestHandler`), bind sur `127.0.0.1` par défaut (refuser `0.0.0.0`
sans flag `--allow-network` explicite), zéro nouvelle dépendance. Le serveur
expose une page HTML (overview tableau) et une API JSON minimale
(`/api/conversations`, `/api/conversation/<id>/summary`) pour le refresh et le
panneau latéral. `dcr html` (génération statique) reste inchangé pour l'usage
non-interactif.

## Rationale

- **Stdlib sur framework** : le besoin est trivial (2-3 endpoints, pas de
  middleware, pas de templating serveur). Flask/FastAPI ajouteraient une
  dépendance + surface de maintenance pour un gain nul. `http.server` suffit
  et reste dans l'esprit "outil CLI léger" du projet.
- **127.0.0.1 par défaut** : les conversations contiennent du code et
  potentiellement des secrets projet. L'exposer sur le LAN sans auth est un
  risque réel. Le défaut local-only élimine ce risque ; `--allow-network`
  est opt-in avec warning.
- **Distinct d'ADR-0004** : MCP = agent IA + coût token ; HTTP local = humain
  + navigateur + zéro token. Les deux coexistent légitimement.
- **`dcr html` conservé** : la génération statique reste utile (partage,
  archive, usage sans serveur). Le serveur réutilise le rendu factorisé.

## Consequences

**Positives** :
- Refresh du tableau sans recharger la page, sync à la demande
- Panneau latéral pour inspection rapide d'une conversation
- Zéro nouvelle dépendance (stdlib uniquement)
- `dcr html` inchangé (pas de régression pour l'usage statique)

**Negatives** :
- Un module supplémentaire à maintenir (`src/dcr/serve.py`)
- Le serveur doit tourner en foreground (pas de daemon) — l'utilisateur garde
  un terminal occupé

**Risques** :
- Bind réseau involontaire → mitigation : défaut `127.0.0.1` + refus
  `0.0.0.0` sans flag explicite + warning
- Sync lent à chaque refresh → mitigation : indicateur de chargement, sync
  incrémental déjà en place, refresh déclenché par l'utilisateur (pas auto)

## Alternatives considerees

1. **Flask/FastAPI** — rejeté : dépendance supplémentaire pour un besoin
   trivial (2-3 endpoints), incompatible avec l'esprit "outil CLI léger".
2. **Ressusciter `server.py` (MCP)** — rejeté : ADR-0004 a rejeté le MCP pour
   coût token permanent ; ce besoin est humain, pas agent.
3. **Auto-refresh via WebSocket** — rejeté : complexité supplémentaire
   (ws server), le bouton manuel suffit au besoin exprimé.
4. **Garder `dcr html` statique + amélioration CLI seulement** — rejeté par
   l'utilisateur (ne permet pas le refresh ni le panneau latéral).

## References

- Plan initial : `PLAN_serve.md` (artefact de processus retire du main le 2026-12-07 ; visible dans l'historique git)
- ADR-0004 : CLI + Skill over MCP server (décision complétée, non supersedée)
