# Strategic Intelligence & Investigation Method Agent (Cloud / GitHub Actions)

Runs automatically in the cloud **every 2 days at 07:00 UTC** (08:00 CET / 09:00 CEST) via GitHub Actions—even when your PC is off—and emails you:
- **8 strategic intelligence stories** (2 per domain across Geopolitics & Security, Economic & Competitive Intelligence, Cyber & OSINT, and Regulatory/Tech/Financial Crime)
- **1 non-repeating intermediate investigation method** rotating across 4 tradecraft tracks

## 5-Minute Setup

### 1. Push this folder to a private GitHub repository
```bash
cd C:\Users\arnod\.gemini\antigravity\scratch\strategic-intel-agent
git init
git add .
git commit -m "Initial strategic intelligence agent"
git branch -M main
git remote add origin https://github.com/<YOUR_USERNAME>/<YOUR_REPO>.git
git push -u origin main
```

### 2. Get your two credentials
1. **Gemini API Key:** Create one at [Google AI Studio](https://aistudio.google.com/apikey).
2. **Gmail App Password:**
   - Go to [Google Account → Security](https://myaccount.google.com/security) (ensure 2-Step Verification is enabled).
   - Search for **App passwords**, create one named `Strategic Intel Agent`, and copy the 16-character password.

### 3. Add GitHub Repository Secrets
In your GitHub repo, go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret Name | Value |
| :--- | :--- |
| `GEMINI_API_KEY` | Your Google AI Studio API key |
| `SMTP_USER` | `arnodegasquet@gmail.com` |
| `SMTP_APP_PASSWORD` | The 16-character Gmail App Password |
| `RECIPIENT_EMAIL` | `arnodegasquet@gmail.com` |

### 4. Test it immediately
Go to your repo's **Actions** tab → **Strategic Intelligence Digest** → click **Run workflow**. You'll receive the formatted HTML email within ~30 seconds, and `memory.json` will automatically commit back to your repo.
