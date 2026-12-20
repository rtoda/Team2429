#!/usr/bin/env bash
# Pack the web apps for the team server (no .env, data, virtual environments or big working files), and say how big it is.
#     tools/pack.sh                      every app
#     tools/pack.sh gear2429_web ...     only these
# Then:  scp /tmp/team2429.tgz <user>@<server>:/tmp/   and on the server, in the code folder:
#        sudo tar -xzf /tmp/team2429.tgz  and  sudo docker compose up -d --build  in each app's folder.
set -e
cd "$(dirname "$0")/.."
apps=("$@")
[ ${#apps[@]} -eq 0 ] && apps=(portal2429_web gear2429_web scout2429_web scope2429_web scope2429 scope2429_robots tunnel2429)
tar --exclude=__pycache__ --exclude=.pytest_cache --exclude=.venv --exclude=data --exclude=vendors --exclude=.env \
    --exclude=training --exclude=build --exclude=voices -czf /tmp/team2429.tgz "${apps[@]}"
ls -lh /tmp/team2429.tgz
