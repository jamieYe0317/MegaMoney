# MegaMoney

Log in, connect your bank through Plaid, then ask a read-only chat agent about your money.

## Run it in a container

1. Copy `.env.example` to `.env` and fill in:
   - `PLAID_CLIENT_ID`, plus `PLAID_SANDBOX_SECRET` and/or `PLAID_PRODUCTION_SECRET`, from
     <https://dashboard.plaid.com/developers/keys>
   - `PLAID_ENV`: `sandbox` for fake banks, `production` for real ones
   - at least one model key: `GEMINI_API_KEY` (free tier, <https://aistudio.google.com/apikey>),
     `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` or `DEEPSEEK_API_KEY`
2. Start it:

   ```bash
   docker compose up --build
   ```

3. Open <http://localhost:8000>, create an account, and press **Connect bank**.
   In Sandbox, pick any bank and sign in with `user_good` / `pass_good`.

Accounts, bank links and chats are saved in `data/db.json`, so they survive a restart.
Stop with `docker compose down`.
