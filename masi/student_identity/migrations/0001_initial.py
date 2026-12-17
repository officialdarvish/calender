from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name="GoogleIdentity",
            fields=[
                ("subject", models.CharField(max_length=255, primary_key=True, serialize=False)),
                ("verified_email", models.EmailField(max_length=150)),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name="GoogleIntent",
            fields=[
                ("nonce_hash", models.CharField(max_length=64, primary_key=True, serialize=False)),
                ("session_hash", models.CharField(db_index=True, max_length=64)),
                ("created", models.DateTimeField(db_index=True)),
                ("expires", models.DateTimeField(db_index=True)),
                ("consumed", models.BooleanField(default=False)),
                ("lang", models.CharField(max_length=2)),
                ("destination", models.CharField(max_length=7)),
            ],
        ),
    ]
