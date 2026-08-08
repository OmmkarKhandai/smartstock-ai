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

| View | What it does |
|---|---|
| Dashboard | machine count, units on hand, open and critical alert counts, recent open alerts |
| Sites | create, edit and delete sites |
| Machines | create, edit and delete machines; a new machine gets its first storage position in the same step |
| Catalogue | create, edit and delete products |
| Stock | stock per machine and product, summed across batches |
| Procurement | suppliers, and purchase orders through draft → placed → received |
| Alerts | filter by status; acknowledge or resolve |

Only the transitions the backend actually allows are offered — a draft
shows *Place*, a placed order shows *Receive*, a received one shows
nothing. Offering a button that will 409 teaches people the app is
unreliable.

Suppliers deactivate rather than delete: one with orders cannot be
removed without orphaning the history, so the UI does not pretend
otherwise.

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
