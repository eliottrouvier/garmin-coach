# garmin-coach

Serveur MCP local et base SQLite pour connecter un compte Garmin Connect à un assistant IA (Antigravity, Claude Desktop ou Codex CLI).

Toutes les données personnelles (tokens OAuth dans `~/.garminconnect`, base SQLite, profil athlète et notes dans `~/.garmin-coach/`) restent en local, en dehors du dépôt.

## Prérequis

1. Un compte Garmin Connect (gratuit, aucune application API à créer).
2. `uv` installé sur l'ordinateur :
   - macOS / Linux :
     ```bash
     curl -LsSf https://astral.sh/uv/install.sh | sh
     ```
   - Windows (PowerShell) :
     ```powershell
     powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
     ```
   *(Si `uv` vient d'être installé, ferme et rouvre ton terminal avant l'étape suivante.)*

## Étape 1 : Installer et connecter Garmin Connect

```bash
git clone https://github.com/eliottrouvier/garmin-coach.git
cd garmin-coach
uv tool install .
garmin-coach-setup
```

*(Si `garmin-coach-setup` n'est pas reconnu, ferme et rouvre ton terminal puis relance la commande.)*

L'assistant exécute tout automatiquement en une seule fois :

1. Demande ton email et mot de passe Garmin Connect une seule fois (plus code MFA si activé) pour générer des tokens OAuth locaux dans `~/.garminconnect` (le mot de passe n'est jamais enregistré sur disque).
2. Importe tout ton historique d'activités et tes zones FC dans `~/.garmin-coach/garmin.db`.
3. Génère `~/.garmin-coach/athlete_profile.md` et initialise `~/.garmin-coach/coach_notes.md`.
4. Configure automatiquement le client IA de ton choix (Antigravity, Claude Desktop ou Codex CLI).

## Étape 2 : Activer dans ton client IA

- **Antigravity** : recharge les serveurs MCP (menu `...` > **MCP Servers**) ou ouvre une nouvelle conversation.
- **Claude Desktop** : quitte complètement l'application puis relance-la.
- **Codex CLI** : ouvre une nouvelle session `codex`.

## Utilisation quotidienne

Aucune commande ni serveur local n'est à relancer après l'installation. Pose directement tes questions dans ton assistant IA : les nouvelles séances sont synchronisées automatiquement à la demande.
