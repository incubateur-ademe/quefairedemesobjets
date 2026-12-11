#!/usr/bin/env bash
# Tests de bout en bout du WAF de la préprod QFDMO :
#   poste -> WAF (quefairedemesdechets.incubateur.ademe.dev, waf-1)
#         -> app Scalingo quefairedemesobjets-preprod (osc-fr1).
# Usage : bash scripts/test-waf-preprod.sh
# Prérequis :
#   - « Public router logs » activés sur l'app Scalingo pour la colonne APP, désactivés juste après ;
#   - CLI scalingo connectée, curl >= 7.83, aucun VPN, WSL avec un curl HTTP/2 pour la rafale.
# Envoie à la préprod des attaques (bloquées par le WAF) et une rafale de
# 1020 requêtes, servies par le nginx de l'app sans passer par Django.
# L'IP du poste est lue sur https://www.cloudflare.com/cdn-cgi/trace.
set -u

BASE="https://quefairedemesdechets.incubateur.ademe.dev"
APP="${APP:-quefairedemesobjets-preprod}"
REGION="${REGION:-osc-fr1}"
WSL_DISTRIB="${WSL_DISTRIB:-Ubuntu}"
TRACE="https://www.cloudflare.com/cdn-cgi/trace"
# Vue Django légère ; le paramètre `waftest` rend chaque URL unique, donc jamais
# servie par le cache du nginx de l'app.
CIBLE="/robots.txt"
# Fichier absent de /static/ : 404 du nginx de l'app, sans passer par Django.
CIBLE_RAFALE="/static/waf-test.txt"
# Limite par IP (waf/waf.yaml, rate_limits.default) : 1000 requêtes sur 10 s.
LIMITE_DEFAUT=1000
FENETRE_MS=10000
RUN="wt$(date +%H%M%S)"
TMP="$(mktemp -d)"
POSTHOG='%7B%22%24initial_person_info%22%3A%7B%22r%22%3A%22%24direct%22%7D%7D'
XSS='%3Cscript%3Ealert(1)%3C%2Fscript%3E'
TESTS=()
declare -A ATT OBS KIND LOC DUREE

compte() { sort | uniq -c | awk '{printf "%sx%s ", $1, $2}'; }

une() {
  local nom="$1" att="$2" adr="$3" code src; shift 3
  : > "$TMP/$nom.corps"; : > "$TMP/$nom.ent"
  code=$(curl -s -g --max-time 60 -o "$TMP/$nom.corps" -D "$TMP/$nom.ent" -w '%{http_code}' "$@" "$adr" 2>/dev/null)
  if [ "$code" = 000 ]; then src=erreur
  elif grep -qi '^via:.*caddy' "$TMP/$nom.ent"; then src=app
  elif grep -qx '404 page not found' "$TMP/$nom.corps"; then src=Traefik
  elif grep -q '<title>Site not available</title>' "$TMP/$nom.corps"; then src=proxy
  else src=WAF; fi
  TESTS+=("$nom"); KIND[$nom]=une; ATT[$nom]="$att"; OBS[$nom]="$code $src"
  LOC[$nom]=$(grep -i '^location:' "$TMP/$nom.ent" | head -1 | cut -d' ' -f2- | tr -d '\r')
  printf '  %-15s %s%s\n' "$nom" "${OBS[$nom]}" "${LOC[$nom]:+ -> ${LOC[$nom]}}"
}

lot() {
  local nom="$1" att="$2" n="$3" chemin="$4" i http; shift 4
  local cfg="$TMP/$nom.cfg"
  : > "$cfg"
  for i in $(seq 1 "$n"); do
    printf 'url = "%s"\noutput = "/dev/null"\n' "$BASE$chemin?waftest=$RUN-$nom-$i" >> "$cfg"
  done
  "${CURL_LOT[@]}" -sS -g --max-time 60 -w '%{http_code} %{http_version} %header{via}\n' "$@" -K - \
    < "$cfg" > "$TMP/$nom.curl" 2> "$TMP/$nom.err"
  DUREE[$nom]=$(sed -n 's/^DUREE //p' "$TMP/$nom.curl")
  grep -v '^DUREE ' "$TMP/$nom.curl" \
    | awk '{ if ($1 == "000") print "000 erreur"; else print $1, (tolower($0) ~ /caddy/ ? "app" : "WAF") }' > "$TMP/$nom.brut"
  http=$(grep -v '^DUREE ' "$TMP/$nom.curl" | awk '$1 != "000" { print "HTTP/" $2 }' | sort -u | paste -sd, -)
  TESTS+=("$nom"); KIND[$nom]=lot; ATT[$nom]="$att"
  OBS[$nom]=$(sed 's/ /_/' "$TMP/$nom.brut" | compte)
  printf '  %-15s %s(%s ms, %s)\n' "$nom" "${OBS[$nom]}" "${DUREE[$nom]:-?}" "${http:-?}"
  if [ -s "$TMP/$nom.err" ]; then
    printf '  %-15s erreurs curl : %s\n' "" "$(sort "$TMP/$nom.err" | uniq -c | head -3 | sed 's/^ *//' | paste -sd';' -)"
  fi
}

# Rafale de limite + 20 requêtes, après une fenêtre de calme : les 20 dernières
# doivent recevoir le 429 du WAF.
rafale() {
  local nom="$1" limite="$2" statut="$3" chemin="$4" n=$(($2 + 20))
  local -a CURL_LOT=("${CURL_RAFALE[@]}")
  sleep $(( FENETRE_MS / 1000 + 1 ))
  lot "$nom" "${limite}x${statut}_app 20x429_WAF" "$n" "$chemin" --parallel-max 300
  KIND[$nom]=rafale
}

ip_test() {
  local nom="$1" att="$2" adr="$3" vu; shift 3
  vu=$(curl -s --max-time 10 "$@" "$adr" 2>/dev/null | tr -d '\r\n')
  TESTS+=("$nom"); KIND[$nom]=ip; ATT[$nom]="${att:-?}"; OBS[$nom]="${vu:-?}"
  printf '  %-15s %s\n' "$nom" "${OBS[$nom]}"
}

conforme() {
  local obs="$1" alt
  local -a alts
  IFS='|' read -ra alts <<< "$2"
  for alt in "${alts[@]}"; do
    [ "${alt#* }" = "${obs#* }" ] || continue
    [ "${alt%% *}" = "*" ] || [ "${alt%% *}" = "${obs%% *}" ] && return 0
  done
  return 1
}

lot_conforme() {
  awk -v att="$2" 'BEGIN { n = split(att, a, "+"); for (i = 1; i <= n; i++) voulu[a[i]] = 1 }
    { vu[$0] = 1; if (!($0 in voulu)) ko = 1 }
    END { for (v in voulu) if (!(v in vu)) ko = 1; exit ko }' "$1"
}

lire_logs() {
  local essai
  for essai in 1 2 3; do
    scalingo --region "$REGION" --app "$1" logs --lines 10000 2>/dev/null \
      | sed 's/\x1b\[[0-9;]*m//g' | grep -E '^[0-9]{4}-[0-9]{2}-[0-9]{2} ' > "$2"
    [ -s "$2" ] && break
    sleep 5
  done
  if [ ! -s "$2" ]; then
    echo "  ÉCHEC : logs de $1 illisibles (CLI ou API Scalingo), colonne APP non vérifiée" >&2
    return 1
  fi
  if ! grep -qE ' status=[0-9]+' "$2"; then
    echo "  ÉCHEC : aucune ligne du routeur dans les logs de $1 : activer « Public router logs » sur l'app, colonne APP non vérifiée" >&2
    return 1
  fi
}

CHRONO='d=$(date +%s%N); "$@"; echo "DUREE $(( ($(date +%s%N) - d) / 1000000 ))"'
CURL_LOT=(sh -c "$CHRONO" sh curl)
if wsl -d "$WSL_DISTRIB" --exec curl -V 2>/dev/null | grep -q HTTP2; then
  CURL_RAFALE=(wsl -d "$WSL_DISTRIB" --exec sh -c "$CHRONO" sh curl -Z)
else
  CURL_RAFALE=(sh -c "$CHRONO" sh curl -Z --parallel-immediate)
  echo "curl avec HTTP/2 introuvable dans WSL ($WSL_DISTRIB) : rafale envoyée sans HTTP/2, peut-être trop lente pour conclure"
fi

IP4=$(curl -4 -s --max-time 10 "$TRACE" 2>/dev/null | sed -n 's/^ip=//p' | tr -d '\r')

echo "RUN=$RUN ($(date '+%H:%M:%S'))  ->  $BASE"
echo "IP du poste : IPv4 ${IP4:-aucune} (la préprod n'a pas d'IPv6)"
echo "== Réponses reçues"
# Le WAF doit voir l'IP du poste, jamais les en-têtes forgés par le visiteur. Sans
# edge, CF-Connecting-IP et X-Ademe-Edge sont ignorés.
ip_test ip_forgee "$IP4" "$BASE/__waf/ip" -4 -H "X-Forwarded-For: 1.2.3.4" -H "CF-Connecting-IP: 198.51.100.7" \
  -H "X-Ademe-Edge: $(printf 'x%.0s' $(seq 1 40))"
lot base "200 app" 3 "$CIBLE"
une xss "403 WAF" "$BASE$CIBLE?waftest=$RUN-xss-1&q=$XSS"
une sqli "403 WAF" "$BASE$CIBLE?waftest=$RUN-sqli-1&id=1%27%20OR%20%271%27%3D%271"
une lfi "403 WAF" "$BASE$CIBLE?waftest=$RUN-lfi-1&file=..%2F..%2F..%2F..%2Fetc%2Fpasswd"
une rce "403 WAF" "$BASE$CIBLE?waftest=$RUN-rce-1&cmd=%3Bcat%20%2Fetc%2Fpasswd"
une scanner "403 WAF" "$BASE/waf-test?waftest=$RUN-scanner-1" -A "sqlmap/1.7.2#stable (https://sqlmap.org)"
une log4j "403 WAF" "$BASE/waf-test?waftest=$RUN-log4j-1" -H 'X-Api-Version: ${jndi:ldap://127.0.0.1/a}'
# Cookie PostHog exclu de l'inspection (waf/coraza/after.conf) ; même valeur sous un autre nom : bloquée.
une fpposthog "200 app" "$BASE$CIBLE?waftest=$RUN-fpposthog-1" -H "Cookie: ph_phc_testwaf_posthog=$POSTHOG"
une fptemoin "403 WAF" "$BASE$CIBLE?waftest=$RUN-fptemoin-1" -H "Cookie: cookie_temoin=$POSTHOG"
# text/plain admis sous /ph/ seulement (waf/coraza/before.conf) : relayé vers PostHog, qui répond.
une ph_textplain "* app" "$BASE/ph/e/?waftest=$RUN-ph_textplain-1" -X POST -H "Content-Type: text/plain" --data-binary '{}'
une textplain "403 WAF" "$BASE$CIBLE?waftest=$RUN-textplain-1" -X POST -H "Content-Type: text/plain" --data-binary '{}'
# PUT et DELETE admis (écran de revue des suggestions), PATCH refusé (waf/coraza/config.conf).
une put "* app" "$BASE$CIBLE?waftest=$RUN-put-1" -X PUT -H "Content-Type: application/json" --data-binary '{}'
une delete "* app" "$BASE$CIBLE?waftest=$RUN-delete-1" -X DELETE
une patch "403 WAF" "$BASE$CIBLE?waftest=$RUN-patch-1" -X PATCH -H "Content-Type: application/json" --data-binary '{}'
une json "400 WAF" "$BASE$CIBLE?waftest=$RUN-json-1" -X POST -H "Content-Type: application/json" --data-binary '{"a":'
une multipart "400 WAF" "$BASE$CIBLE?waftest=$RUN-multipart-1" -X POST -H "Content-Type: multipart/form-data; boundary=xyz" \
  --data-binary $'--xyz\r\nContent-Disposition: form-data; name="a"\r\n\r\nb\r\n'
# Limite de taille du WAF (12,5 Mio). `Expect:` retire l'en-tête que curl ajoute aux gros envois (règle 920450).
head -c 13631488 /dev/zero | tr '\0' a > "$TMP/gros.txt"
une gros "413 WAF" "$BASE$CIBLE?waftest=$RUN-gros-1" -X POST -H "Expect:" \
  -H "Content-Type: application/x-www-form-urlencoded" --data-binary "@$TMP/gros.txt"
ARGS=$(seq 0 1000 | sed 's/.*/a&=1/' | paste -sd'&' -)
une args_1001 "400 WAF" "$BASE$CIBLE?waftest=$RUN-args_1001-1&$ARGS"
une chemin_brut "403 WAF|* app" "$BASE/waf-test/..$CIBLE?waftest=$RUN-chemin_brut-1" --path-as-is
une chemin_encode "403 WAF|* app" "$BASE/waf-test/%2e%2e$CIBLE?waftest=$RUN-chemin_encode-1" --path-as-is
KIND[chemin_brut]=chemin; KIND[chemin_encode]=chemin
une hote_inconnu "503 proxy" "$BASE$CIBLE?waftest=$RUN-hote_inconnu-1" -H "Host: inconnu.invalid"
lot jsonvol "400 WAF" 200 "$CIBLE" --rate 20/s -X POST -H "Content-Type: application/json" --data-binary '{"a":'
rafale rl_defaut "$LIMITE_DEFAUT" 404 "$CIBLE_RAFALE"

echo "== Attente de 20 s pour l'arrivée des logs de l'app"
sleep 20
ok_app=1
lire_logs "$APP" "$TMP/app.log" || ok_app=0

echo "== Verdicts (RUN=$RUN)"
echo "  Source : app = réponse de l'app à travers le WAF (en-tête Via: Caddy), WAF = réponse du WAF,"
echo "           Traefik = 404 de Traefik, proxy = « Site not available » de Coolify/Traefik pour un"
echo "           domaine inconnu."
printf '  %-15s %-22s %-34s %-16s %s\n' TEST ATTENDU "REÇU" APP VERDICT
echecs=0
for t in "${TESTS[@]}"; do
  voulu=0
  case "${KIND[$t]}" in
    ip) [ "${OBS[$t]}" = "${ATT[$t]}" ] && v=OK || v=ÉCHEC ;;
    lot) lot_conforme "$TMP/$t.brut" "${ATT[$t]}" && v=OK || v=ÉCHEC
         voulu=$(grep -c ' app$' "$TMP/$t.brut") ;;
    rafale) if [ "${OBS[$t]% }" = "${ATT[$t]}" ]; then v=OK
            elif [ "${DUREE[$t]:-99999}" -ge "$FENETRE_MS" ]; then v="? (envoi en ${DUREE[$t]:-?} ms, plus que la fenêtre de la limite)"
            else v=ÉCHEC; fi
            voulu=$(grep -c ' app$' "$TMP/$t.brut") ;;
    *) conforme "${OBS[$t]}" "${ATT[$t]}" && v=OK || v=ÉCHEC
       [ "${OBS[$t]#* }" = app ] && voulu=1 ;;
  esac
  app=""
  if [ "${KIND[$t]}" != ip ]; then
    if [ "$ok_app" = 1 ]; then
      lignes=$(grep "waftest=$RUN-$t-" "$TMP/app.log" | grep -E ' status=[0-9]+')
      n=$(printf '%s' "$lignes" | grep -c .)
      app=$(printf '%s\n' "$lignes" | grep -oE ' status=[0-9]+' | cut -d= -f2 | compte)
      app="${app:--}"
      if [ "${KIND[$t]}" = chemin ] && [ "$voulu" = 1 ]; then
        printf '%s' "$lignes" | grep -Eqi '/\.\./|%2e%2e' && v="ÉCHEC (.. reçu par l'app)" || v="OK (chemin nettoyé avant le WAF)"
      fi
      [[ "$v" == OK* ]] && [ "$n" != "$voulu" ] && v="ÉCHEC (app : $n reçue(s), $voulu attendue(s))"
    else
      app="?"
    fi
  fi
  [[ "$v" == OK* ]] || echecs=$((echecs + 1))
  printf '  %-15s %-22s %-34s %-16s %s\n' "$t" "${ATT[$t]}" "${OBS[$t]}" "$app" "$v"
done
echo "== $echecs test(s) en échec ou non concluant(s) sur ${#TESTS[@]}"
echo "Fichiers : $TMP"
