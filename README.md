# fitcheck

Private search engine for influencer outfits. Type "red t-shirt" or "lehenga for sangeet" and see how the
influencers you follow styled it. Everything runs in the cloud on free tiers.

| Piece | Where | Folder |
| --- | --- | --- |
| App (search, look detail, influencers) | Next.js on Netlify | `web/` |
| Database, photos, login | Supabase project `fitcheck` | `supabase/` |
| Scrapers (Instagram, Pinterest, Pexels, Bluesky, video frames) | GitHub Actions | `workers/`, `.github/workflows/` |
| Tagging and search embeddings | Modal (GPU) | `modal_app/` |
| Tag list (garments, colours, occasions, festivals...) | one JSON file | `vocab/vocab.json` |

## One-time setup

### 1. GitHub secrets (Settings → Secrets and variables → Actions)

| Secret | What to put |
| --- | --- |
| `SUPABASE_URL` | `https://upjjgdepdmjrsmqncgdc.supabase.co` |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase dashboard → Project Settings → API keys → `service_role` (secret) |
| `IG_USERNAME` | the throwaway Instagram username |
| `IG_PASSWORD` | the throwaway Instagram password |
| `FITCHECK_API_TOKEN` | any long random string (shared by the app and Modal) |
| `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` | modal.com → Settings → API tokens → New token |
| `MODAL_TRIGGER_URL` | after the first Modal deploy: `https://<workspace>--fitcheck-api-web.modal.run/trigger` |
| `IG_SESSION_B64` *(optional)* | only if password login keeps hitting security checks, see below |

Throwaway account tips: turn two-factor login **off**, follow a few accounts, and open it in the Instagram app
now and then. The first run logs in with the password and caches the session in Supabase, so later runs don't log in again.

If Instagram asks for a security check: open the throwaway account in the Instagram app and tap "This was me", then
run **Scrape Instagram** manually with "Try the throwaway account again now" ticked. If it keeps happening, make a
session file in a GitHub Codespace (free with GitHub Student):
`pip install instaloader && instaloader --login YOUR_THROWAWAY` (enter the code it asks for), then
`base64 -w0 ~/.config/instaloader/session-YOUR_THROWAWAY` and paste the output into the `IG_SESSION_B64` secret.

### Pexels and Bluesky (no account to babysit)
**Scrape Pexels and Bluesky** runs every 6 hours. Both use official, free APIs with no approval step.
- **Pexels**: rows like `pexels,men street style,20,men` (a search). Needs the `PEXELS_API_KEY` secret: sign up at
  https://www.pexels.com/api/ and copy the key (free, instant). Photos are free to use under the Pexels licence;
  each saved look links to the photo's page and credits the photographer.
- **Bluesky**: rows like `bluesky,someone.bsky.social,20,men` (an account's own photo posts, no login needed) or
  `bluesky,menswear,20,men` (a hashtag without the #). Bluesky requires a login for hashtag search: add
  `BSKY_HANDLE` and `BSKY_APP_PASSWORD` (Bluesky → Settings → Privacy and security → App passwords; read-only use).
  Posts labelled adult/graphic and authors who opted out of logged-out viewing are skipped.

The last number is the most new posts per source per run. Repeated photos are never saved twice.
Add one on the Influencers page by typing `#menswear` or `pexels: men street style`.

### Reddit (inactive)
Reddit declined API access for this project (Dec 2026) and has closed logged-out access, so this workflow's
schedule is off. The code stays in case access is granted later.
**Scrape Reddit** runs every 6 hours. It uses Reddit's official Data API with read-only, app-only OAuth (no
password, no login to refresh). For each subreddit in `seed/influencers.csv` (`reddit,<subreddit>,<max new posts per run>,<gender>`)
it takes the best image posts of the last day (score 20 or more by default), skips NSFW, spoilers, videos,
text and link posts, saves them like any other post and starts **Tag photos**. Each subreddit shows up on the
Influencers page as `r/<name>`, and you can add one there by typing `r/<name>`.

1. Request API access. Since late 2025 Reddit approves new apps by hand: sign in, open
   https://www.reddit.com/prefs/apps, choose **create another app**, type **script**, redirect URI
   `http://localhost:8080`, and describe it honestly ("personal, non-commercial: reads public image posts from a
   few fashion subreddits a few times a day to build a private outfit search; no posting, no resale, no AI
   training"). If the page sends you to a form instead, fill in Reddit's developer access request with the same text.
2. Once approved, add the secrets `REDDIT_CLIENT_ID` (the string under the app name), `REDDIT_CLIENT_SECRET`
   (the "secret"), and `REDDIT_USERNAME` (your Reddit username, used only in the User-Agent Reddit asks for).

Until the secrets exist the workflow stops quietly with a notice instead of failing. Tune it with the `reddit`
row in the Supabase `settings` table, e.g. `{"min_score": 20, "min_score_by_sub": {"streetwear": 100}}`.

### 2. Deploy the tagger
Run the **Deploy tagger to Modal** workflow (Actions tab). It copies the Supabase secrets into Modal and deploys.
Copy the URL it prints for `fitcheck-api-web` into the `MODAL_TRIGGER_URL` secret (add `/trigger`) and into the
app's `MODAL_EMBED_URL` (without `/trigger`).

### 3. Seed tags and influencers
Edit `seed/influencers.csv`, then run **Seed tags and influencers**. Scrapers run every 2 hours
(one Instagram profile per run, on purpose), or start **Scrape Instagram** by hand.

### 4. The app (Netlify)
Base directory `web`. Environment variables: see `web/.env.example`. Sign in once with your email: the first
account to sign in becomes the owner, and nobody else can see anything.

## How tagging works
Each photo is split into pieces (top, bottom, dress, shoes, bag...) by a clothes segmentation model. Each piece
gets its type (116 types including Indian wear), colour read from its pixels, pattern, fabric, fit, sleeve,
neckline and length. The whole look gets occasion (including Indian festivals and wedding events), season, style,
vibe, palette, accessories (jhumkas, maang tikka...) and menswear/womenswear. Hashtags, captions and the post
date add evidence. For videos, the scraper keeps the sharpest distinct frames and the tagger keeps the best 3.
To add or rename tags, edit `vocab/vocab.json` and push: the tags sync and the tagger redeploys. Run the deploy
workflow with "Re-tag every image" to apply new tags to old photos. 
