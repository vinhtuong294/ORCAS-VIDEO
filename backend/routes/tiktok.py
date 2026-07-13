from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse


router = APIRouter(prefix="/tiktok", tags=["tiktok"])


@router.get("/callback", response_class=HTMLResponse)
async def tiktok_callback(request: Request):
    params = dict(request.query_params)
    code = params.get("code")
    state = params.get("state")

    return f"""
    <!doctype html>
    <html>
      <head>
        <meta charset="utf-8" />
        <title>ORCAS TikTok Callback</title>
        <style>
          body {{
            font-family: Arial, sans-serif;
            background: #0f172a;
            color: #e5e7eb;
            display: grid;
            min-height: 100vh;
            place-items: center;
            margin: 0;
          }}
          main {{
            max-width: 640px;
            padding: 32px;
            background: #111827;
            border: 1px solid #334155;
            border-radius: 12px;
          }}
          h1 {{ color: #22c55e; }}
          code {{
            display: block;
            word-break: break-all;
            background: #020617;
            padding: 12px;
            border-radius: 8px;
          }}
        </style>
      </head>
      <body>
        <main>
          <h1>TikTok authorization callback received</h1>
          <p>ORCAS backend is reachable. After app keys are configured, this page will exchange the authorization code for tokens.</p>
          <p><strong>code</strong></p>
          <code>{code or "No code received yet"}</code>
          <p><strong>state</strong></p>
          <code>{state or "No state received yet"}</code>
        </main>
      </body>
    </html>
    """
