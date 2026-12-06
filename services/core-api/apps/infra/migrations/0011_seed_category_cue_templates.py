from django.db import migrations

OVERVIEW = ["overview", "context.account", "context.health"]
SEEDS = {
    "compute": OVERVIEW,
    "storage": OVERVIEW,
    "network": OVERVIEW,
    "access": ["context.account", "context.access", "context.security"],
    "security": ["context.security", "context.access", "context.account"],
}


def seed(apps, schema_editor):
    Category = apps.get_model("categories", "Category")
    Row = apps.get_model("infra", "CategoryCueTemplate")
    for slug, templates in SEEDS.items():
        category = Category.objects.filter(slug=slug).first()
        if category is None:
            continue
        for order, template in enumerate(templates):
            Row.objects.get_or_create(
                category=category, template=template, defaults={"sort_order": order}
            )


class Migration(migrations.Migration):
    dependencies = [
        ("infra", "0010_category_cue_templates"),
        ("categories", "0007_private_categories"),
    ]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
