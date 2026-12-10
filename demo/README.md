# Demo

A static page of example day plans: https://yourdaytrip.pedrofigueiredoproject.workers.dev

The plans are computed ahead of time by the code-only planner (`planner.plans`, no language model) and saved as JSON in `site/data/`. The page is the planner's test page with the request form replaced by a list of examples. There is no server, model call or API key behind it.

## Rebuild

Needs the timetable feeds and map data (see the main README, "Data"). From the repo root:

```bash
PYTHONPATH=planner:places:engine python demo/build.py
```

Every example date must fall inside every feed's calendar; the script stops otherwise. Commit `demo/site/` and push. The Cloudflare Worker (`wrangler.jsonc`) redeploys `demo/site/` on every push to `main`.
