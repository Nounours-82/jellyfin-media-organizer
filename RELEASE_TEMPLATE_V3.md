## Jellyfin Organizer X.Y.Z

### Correctifs

- 
- 

### Optimisations

- 
- 

### Compatibilité

- `targetAbi`: `12.4.0.0` (adapter si besoin)
- Vérifier la cohérence de version dans `plugin/meta.json`, `plugin/Jellyfin.Plugin.Organizer.csproj` et `plugin/Organizer.cs`.

### Checklist avant publication

- [ ] Tests Python ciblés en WSL (batch/scan/report) passent.
- [ ] Vérification compat plugin (Jellyfin 13) passe.
- [ ] `manifest.json` pointe bien vers le zip/tag de la version.
- [ ] Release GitHub créée avec `zip` + `zip.sha256`.
