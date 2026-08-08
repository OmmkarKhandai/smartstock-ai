# SmartStock AI — frontend (M9)

React + TypeScript + Tailwind v4, built with Vite. Talks to the backend
over the same HTTP API everything else uses.

## Running it

The backend must be up first (see the repo root `CLAUDE.md`), and there
must be something to look at — run the simulator, which prints the login
it creates:

```bash
npm install
npm run dev      # http://localhost:5173
npm run build    # type-check and production build
```

Sign in with the email the simulator printed and the password
`simulated-hardware-1`.

## Views

| View | What it shows |
|---|---|
| Dashboard | machine count, units on hand, open and critical alert counts, recent open alerts |
| Machines | every machine with its type and units on hand |
| Stock | stock per machine and product, summed across batches |
| Alerts | filter by status; acknowledge or resolve |

## Notes

- **CORS**: the backend allows named origins only, never `*`. The API
  authenticates with a bearer token, so a wildcard would let any page a
  signed-in user visits call it on their behalf. Add origins via
  `CORS_ORIGINS` in the backend `.env`.
- **The token** is held in memory with a copy in `sessionStorage`, so a
  refresh does not sign you out but closing the tab does. Neither that
  nor `localStorage` survives XSS — the real fix is an httpOnly cookie,
  which needs a backend change and was left out of this milestone rather
  than half-done.
- **Login may ask for a tenant id.** Emails are unique per tenant, not
  globally, so the same address can exist twice. The backend answers 409
  in that case and the field appears then, rather than being on the form
  for everyone.
