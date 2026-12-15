from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("qfdmd", "0095_sites_conformes_4"),
    ]

    operations = [
        migrations.CreateModel(
            name="ConsentSettings",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "banner_text",
                    models.TextField(
                        default="Nous mesurons la fréquentation de ce site avec PostHog, de façon anonyme et sans cookie. En acceptant le cookie, vous nous aidez à améliorer le service : nous comprenons mieux votre parcours d'une visite à l'autre.",
                        help_text="Affiché dans le bandeau de consentement, au-dessus des boutons.",
                        verbose_name="Texte du bandeau",
                    ),
                ),
                (
                    "panel_text",
                    models.TextField(
                        default="Par défaut, nous mesurons la fréquentation du site avec PostHog de façon anonyme : un identifiant temporaire est gardé dans votre navigateur le temps de votre visite, puis effacé à la fermeture de l'onglet. Aucun cookie n'est déposé. Si vous acceptez le cookie PostHog, cet identifiant est conservé jusqu'à six mois : nous recueillons ainsi davantage d'informations sur votre parcours, ce qui nous permet d'améliorer l'expérience utilisateur.",
                        help_text="Affiché en tête du panneau « Personnaliser » et de « Gestion des cookies » dans le pied de page.",
                        verbose_name="Texte du panneau de personnalisation",
                    ),
                ),
            ],
            options={
                "verbose_name": "Consentement aux cookies",
            },
        ),
    ]
