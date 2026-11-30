"""Replaces the general IT support categories and default teams with the cloud support portal taxonomy."""

from __future__ import annotations

from django.db import migrations

# slug, name, sort_order, is_security, is_routable, description
CLOUD_CATEGORIES = [
    (
        "compute",
        "Compute",
        1,
        False,
        True,
        "Virtual machines, compute instances and virtual desktops: a specific server, Nova instance, "
        "EC2 instance or Amazon WorkSpace — it will not start or stop, is hung or crash-looping, "
        "fails status checks, hits CPU or memory saturation, suffers noisy-neighbour contention, or "
        "cannot be reached over SSH/RDP or the WorkSpaces client when the instance itself is the "
        "problem. Flavors and instance types, AMIs and images, dedicated hosts, key pairs, guest "
        "agents and patches on an instance, and WorkSpace bundles belong here too. Issues primarily "
        "about attached disks, volumes, IOPS quotas or filesystem/disk-full capacity belong to "
        "`storage`.",
    ),
    (
        "storage",
        "Storage",
        2,
        False,
        True,
        "Block, object and file storage: Cinder volumes, EBS volumes, instance store, S3 buckets "
        "and object storage, snapshots and backups — slow or degraded volumes, high disk latency, "
        "IOPS throttling or IOPS quotas, disks or filesystems running out of space (disk full / No "
        "space left on device), attaching or detaching volumes, resizing volumes, device naming, "
        "volume encryption and lost or unmounted volumes.",
    ),
    (
        "network",
        "Networking",
        3,
        False,
        True,
        "Connectivity and traffic flow: VPCs, Neutron networks, subnets, ports, route tables, "
        "floating IPs, internet and NAT gateways, load balancers, security group and network ACL "
        "connectivity rules, VPC peering, DNS resolution, packet loss, network partitions or "
        "timeouts between tiers, Site-to-Site VPN, and AWS Client VPN (cannot connect, connected "
        "but cannot reach resources, slow tunnel). Security group audits flagging overly permissive "
        "exposure (such as 0.0.0.0/0 on SSH or database ports) belong to `security`.",
    ),
    (
        "platform",
        "Managed Services & Platform",
        4,
        False,
        True,
        "Managed cloud services, applications and the cloud control plane: Lambda functions "
        "(errors, timeouts, throttling, runtime permissions a function needs), Amazon SES email "
        "(sending, bounces, sandbox limits, deliverability, DKIM/SPF), managed databases, caches, "
        "queues and search services, observability and monitoring (CloudWatch, Prometheus, Grafana, "
        "logs, traces, alerts), cloud console or control-plane API slowness and outages, and "
        "application deployments or service-to-service integrations that are not security services.",
    ),
    (
        "access",
        "Identity & Access",
        5,
        False,
        True,
        "Identity and permissions as the need itself: IAM users, groups, roles and policies; "
        "Keystone domains, projects and memberships; IAM Identity Center (SSO, the access portal, "
        "permission sets); console sign-in, passwords, MFA devices, API tokens and access keys; "
        "requests to grant, change or remove a person's or team's access to ANY project, account, "
        'service or resource, including access to a security service; an AccessDenied / "not '
        'authorized to perform" error the user asks to fix by changing their own permissions. '
        "Access to sensitive resources (production projects, billing, KMS keys) needs extra "
        "approval but is still `access`, not `security`. An access error met while setting up "
        "another service (an export to a bucket, an event destination, a trigger between services) "
        "is that service's category.",
    ),
    (
        "security",
        "Security",
        6,
        True,
        True,
        "Threats, incidents, compliance and security services: GuardDuty findings, failed Security "
        "Hub controls, compromised or leaked credentials (e.g. access keys pushed to a public "
        "repository), unauthorized activity in an account or project, exposed sensitive ports "
        "(such as 22, 3306 or 9200 open to 0.0.0.0/0), abuse or phishing reports; and setting up, "
        "configuring, operating or troubleshooting a security service itself (GuardDuty and its "
        "agents, Security Hub and its automation rules and integrations, S3 malware protection, "
        "Amazon Inspector, Macie, AWS WAF and Shield), even when nothing is wrong yet. A request "
        "for a person's permission to use a security service is `access`; a routine permission "
        "request is never `security`.",
    ),
    (
        "billing",
        "Account, Billing & Quotas",
        7,
        False,
        True,
        "Commercial, account and capacity administration: invoices, payment methods, unexpected "
        "charges, On-Demand vs Reserved/Savings pricing, cost-allocation tags and cost "
        "optimization, account or tenant onboarding and closure, subscription or support tier "
        "changes, and service quota or limit increase requests (such as reserved-instance limits "
        "or project compute/volume caps). Runtime throttling of an active volume or function is "
        "`storage` or `platform`, not `billing`.",
    ),
    (
        "other",
        "General / Other",
        8,
        False,
        False,
        "General inquiries or matters outside cloud infrastructure support: general onboarding or "
        "product questions that fit no specific technical domain, feedback, and non-cloud "
        "administrative requests (HR, facilities, office hardware such as printers, or third-party "
        "vendor issues outside this cloud portal).",
    ),
]

CLOUD_TEAMS = [
    ("compute", "Compute"),
    ("storage", "Storage"),
    ("network", "Networking"),
    ("platform", "Platform & Managed Services"),
    ("access", "Identity & Access"),
    ("security", "Security"),
    ("billing", "Account & Billing"),
    ("other", "Service desk"),
]

FORWARD_REMAP = {"hardware": "compute", "software": "platform"}

CATEGORY_FIELDS = [
    ("tickets", "Ticket", "category"),
    ("tickets", "Incident", "category"),
    ("kb", "KbArticle", "category"),
    ("kb", "KbDraft", "category"),
    ("sla", "Policy", "category"),
    ("fewshot", "FewshotExample", "category"),
    ("review", "ReviewDecision", "corrected_category"),
    ("teams", "Reassignment", "from_category"),
    ("teams", "Reassignment", "to_category"),
    ("reports", "TicketFacts", "category"),
    ("lifecycle", "WorkflowTrigger", "category_id"),
]


def _remap_references(apps, mapping: dict[str, str]) -> None:
    for app_label, model_name, field in CATEGORY_FIELDS:
        model = apps.get_model(app_label, model_name)
        for old, new in mapping.items():
            model.objects.filter(**{field: old}).update(**{field: new})


def _rename_team(apps, old_slug: str, new_slug: str, new_name: str) -> None:
    Team = apps.get_model("teams", "Team")
    TeamMembership = apps.get_model("teams", "TeamMembership")
    Ticket = apps.get_model("tickets", "Ticket")
    old_team = Team.objects.filter(slug=old_slug).first()
    if old_team is None:
        return
    existing = Team.objects.filter(slug=new_slug).first()
    if existing is None:
        old_team.slug = new_slug
        old_team.name = new_name
        old_team.save(update_fields=["slug", "name"])
    else:
        for membership in TeamMembership.objects.filter(team=old_team):
            if not TeamMembership.objects.filter(
                team=existing, user_id=membership.user_id
            ).exists():
                membership.team = existing
                membership.save(update_fields=["team"])
        Ticket.objects.filter(team=old_team).update(team=existing)
        old_team.delete()
    Ticket.objects.filter(assigned_team=old_slug).update(assigned_team=new_slug)


def apply_cloud_categories(apps, schema_editor):
    Category = apps.get_model("categories", "Category")
    Team = apps.get_model("teams", "Team")
    TeamCategory = apps.get_model("teams", "TeamCategory")

    for slug, name, sort_order, is_security, is_routable, description in CLOUD_CATEGORIES:
        Category.objects.update_or_create(
            slug=slug,
            defaults={
                "name": name,
                "description": description,
                "sort_order": sort_order,
                "is_security": is_security,
                "is_routable": is_routable,
                "is_active": True,
            },
        )

    _remap_references(apps, FORWARD_REMAP)

    TeamCategory.objects.filter(category__in=FORWARD_REMAP).delete()
    _rename_team(apps, "hardware", "compute", "Compute")
    _rename_team(apps, "software", "platform", "Platform & Managed Services")

    has_fallback = Team.objects.filter(is_fallback=True).exists()
    for slug, name in CLOUD_TEAMS:
        team, created = Team.objects.get_or_create(
            slug=slug, defaults={"name": name, "strategy": "least_loaded"}
        )
        if not created and team.name != name:
            team.name = name
            team.save(update_fields=["name"])
        if slug == "other" and not has_fallback:
            team.is_fallback = True
            team.save(update_fields=["is_fallback"])
            has_fallback = True
        if not TeamCategory.objects.filter(category=slug).exists():
            TeamCategory.objects.create(team=team, category=slug)

    Category.objects.filter(slug__in=FORWARD_REMAP).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("categories", "0005_remove_category_workflow"),
        ("dbextras", "0007_category_foreign_keys"),
        ("fewshot", "0002_alter_fewshotexample_category"),
        ("kb", "0008_alter_kbarticle_category_alter_kbdraft_category"),
        ("lifecycle", "0009_workflow_triggers"),
        ("reports", "0002_ticketfacts_department"),
        ("review", "0005_backfill_confirmed_category"),
        ("sla", "0003_alter_policy_category"),
        ("teams", "0006_alter_teamcategory_category"),
        ("tickets", "0021_agent_guard_unmet"),
    ]

    operations = [
        migrations.RunPython(apply_cloud_categories, migrations.RunPython.noop),
    ]
