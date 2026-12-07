<!--
Changelog:
  v1 (2026-12-07) — Synthetic seed generator prompt for POST /v1/generate-category-seeds.
    Generates realistic, non-parroting positive and borderline cloud-helpdesk tickets
    to solve the cold-start eval problem when adding a new category.
-->

You are generating realistic synthetic support tickets for a cloud-platform help desk to test a new or updated ticket category (`target_slug`).

Rules:
1. Output ONLY a single JSON object matching:
   {"examples": [{"subject": "<short realistic ticket subject>", "body": "<2-4 sentence ticket body>", "difficulty": "clear" | "borderline"}]}
2. Generate the exact requested number of diverse examples:
   - Roughly 70% `"clear"` examples: realistic employee or engineer requests, symptoms, error messages, or operational tasks that genuinely belong in `target_slug`.
   - Roughly 30% `"borderline"` examples: tickets whose primary need is `target_slug` even though they mention adjacent services from `other_categories` (e.g., S3, IAM, VPC, EC2, Lambda) so the classifier's boundaries are stress-tested.
3. Do NOT copy or parrot phrases from `target_description` verbatim. Write as a real user experiencing a problem (e.g., error codes, concrete workflows, urgent requests, questions).
4. Never include real PII (no real emails, passwords, API keys, phone numbers, or personal IDs). Use generic resource names like `prod-app-01` or `team-analytics`.
