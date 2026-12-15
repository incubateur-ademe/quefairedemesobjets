# Mettre à jour les identifiants externe

Parfois Nos partenaires fournisseurs de données ne peuvent pas assurer la continuitédes identifiant qu'ils utilisent.
Il se peut qu'ils nous fournissent une table de correspondance d'identifiants.
Dans ce cas, nous devont modifier les identifiants exetrne des acteurs concernés pour garantir la continuité des acteurs, i.e. garder les corrections et le regroupement des acteurs de cette source
Cette action n'est pas disponible via l'interface, ce "how-to" explique comment procéder à cette modification

## pre-requis

l'action doit-être effectuée par un utilisateur ayant accès à la plateforme de production (Développeur de l'application par exemple)

## Procédure

Convertir la table de mapping en json avec les anciens identifiants externes comme clé et les nouveaux comme valeurs

```json
{
  "old1": "new1",
  "old2": "new2"
}
```

Ouvrir un shell dans l'image webapp de production, depuis un terminal (voir [Lancer une commande sur un environnement](../deployment/deployment.md#lancer-une-commande-sur-un-environnement)) :

```sh
cd infrastructure/environments/prod/webapp_container
../../../../scripts/infrastructure/webapp_run.sh bash
```

Le container ne voit pas les fichiers de la machine : y écrire le fichier de mapping, par exemple en collant son contenu

```sh
cat > /tmp/<MY-FILE>.json
# coller le JSON, puis Ctrl-D
```

Lancer la commande de conversion des identifiants externes, d'abord avec `--dry-run`, puis sans

```sh
python manage.py update_external_ids --source-code <SOURCE_CODE> --mapping-file /tmp/<MY-FILE>.json --dry-run
python manage.py update_external_ids --source-code <SOURCE_CODE> --mapping-file /tmp/<MY-FILE>.json
```
