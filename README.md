# Stations site

## Set-up (once)
1. At notion.so/my-integrations, create an internal integration with **read content** only. Copy its token.
2. In Notion, connect it (••• > Connections) to All Stations **and** the Countries and operators databases it links to.
3. Create a GitHub repository and upload these files, including the `.github` folder. Do not upload the CSV exports: they hold private notes.
4. Settings > Secrets and variables > Actions: add `NOTION_TOKEN` and `NOTION_DATABASE_ID` (the 32-character ID in the database link).
5. Settings > Pages > Source: **GitHub Actions**.
6. Actions > Update stations site > Run workflow.
7. Custom domain: enter `stations.harryburr.com` in Pages settings and add a CNAME DNS record pointing to `<your-username>.github.io`.

It then rebuilds hourly. Use "Run workflow" for an immediate update. GitHub pauses schedules on public repositories after 60 days without repository activity; re-enable it in the Actions tab.

## Preview from a CSV
    python3 build.py --csv export_all.csv
then open dist/index.html. (On Windows, change `%-d` to `%#d` in build.py.)
