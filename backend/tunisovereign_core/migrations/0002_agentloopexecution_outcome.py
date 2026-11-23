from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("tunisovereign_core", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="agentloopexecution",
            name="proposal_code",
            field=models.CharField(blank=True, db_index=True, default="", max_length=32),
        ),
        migrations.AddField(
            model_name="agentloopexecution",
            name="outcome",
            field=models.CharField(blank=True, db_index=True, default="", max_length=24),
        ),
    ]
