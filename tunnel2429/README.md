# tunnel2429: the team's Cloudflare Tunnel

One small container, `cloudflared`, that carries every team site from Cloudflare to the server. It dials **out** to Cloudflare, so the
router (at home or at school) needs no open ports, and no app's port has to be open on the server's network either: the tunnel reaches
each app by its container name on a private Docker network called `team2429`.

```
Cloudflare (Access sign-in) --> Cloudflare Tunnel --> cloudflared --(Docker network "team2429")--> portal:8030
                                                                                                --> gear:8020   (Skill2429, Pit2429)
                                                                                                --> scout:8010
                                                                                                --> scope:8000
```

It has its own folder so that no app owns it: rebuilding or restarting Scope (or any app) no longer drops the other sites.

## Set up (once per server)

```bash
sudo docker network create team2429          # the private network the apps and the tunnel share
cd tunnel2429 && cp .env.example .env        # then put the tunnel's token in .env
sudo docker compose up -d
```

In the Cloudflare dashboard, **Zero Trust → Networks → Tunnels → the team's tunnel → Public hostnames**, each hostname's service is a
container name (type HTTP):

| Hostname | Service |
|---|---|
| `team.frc2429.org` | `http://portal:8030` |
| `gear.frc2429.org` | `http://gear:8020` |
| `scout.frc2429.org` | `http://scout:8010` |
| `scope.frc2429.org` | `http://scope:8000` |

Each app's own `docker-compose.yml` joins the `team2429` network, so start order does not matter once the network exists. An app's
port is published to the server itself only (`127.0.0.1`), for checks like `curl http://localhost:8030/healthz`; set `PORTAL_BIND`,
`GEAR_BIND` or `SCOUT_BIND` to `0.0.0.0` in that app's `.env` only if it really must be reachable from the network (over Tailscale, say).
With the Cloudflare sign-in on, a visit that skips Cloudflare gets "Not signed in" anyway.

## Moving from the old setup (the tunnel inside scope2429_web)

1. Unpack the new code on the server as usual, and create the network: `sudo docker network create team2429`.
2. Move the `TUNNEL_TOKEN=` line from `scope2429_web/.env` into `tunnel2429/.env`. In `portal2429_web/.env`, `scout2429_web/.env` and
   `scope2429_web/.env`, set `ROSTER_URL=http://gear:8020`.
3. In the dashboard, change the four public hostnames' services to the container names above (the sites stop answering until step 5).
4. In `scope2429_web`: `sudo docker compose up -d --build --remove-orphans` (`--remove-orphans` stops the old tunnel container).
5. In `portal2429_web`, `gear2429_web`, `scout2429_web`: `sudo docker compose up -d --build`; then in `tunnel2429`:
   `sudo docker compose up -d`.
6. Check each site, and `sudo docker compose logs --tail 20` here: "Registered tunnel connection" means it is up.

## If the token leaks (or the server is stolen)

Delete the tunnel in the dashboard, create a new one with the same four public hostnames, put its token in `.env`, and
`sudo docker compose up -d`. A tunnel's token lets someone serve that tunnel's hostnames, nothing else in the Cloudflare account.
