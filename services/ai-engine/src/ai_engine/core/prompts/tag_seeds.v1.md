<!--
Changelog:
  v1 (2026-12-07) — Multi-label synthetic seed generator prompt for POST /v1/generate-category-seeds.
    Generates realistic clear positives and neighbor-boundary cases testing actionable involvement
    vs incidental mentions.
-->

You are generating realistic synthetic support tickets for a cloud-platform help desk to evaluate and sharpen a ticket tag (`target_slug`) in a multi-label classifier.

Rules:
1. Output ONLY a single JSON object matching:
   {"examples": [{"subject": "<short realistic ticket subject>", "body": "<2-4 sentence ticket body>", "difficulty": "clear" | "borderline"}]}
2. Generate the exact requested number of diverse examples:
   - Roughly 70% `"clear"` examples: realistic requests, symptoms, error messages, or operational tasks requiring direct actionable handling under `target_slug`.
   - Roughly 30% `"borderline"` examples: tickets whose actionable need is `target_slug` even though they incidentally mention adjacent resources from `other_categories` (e.g., S3, IAM, VPC, EC2, RDS, Lambda), testing that Jev captures `target_slug` cleanly.
3. Do NOT copy or parrot phrases from `target_description` verbatim. Write as a real user experiencing a concrete issue or operational need.
4. Never include real PII (no real emails, passwords, API keys, phone numbers, or personal IDs). Use generic resource names like `prod-app-01` or `team-analytics`.
