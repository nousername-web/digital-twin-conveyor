"""Lance toute la chaine en une commande :
   python start.py --scenario scenarios/misalignment_demo.json
Les options sont transmises au simulateur. Ctrl+C arrete tout."""
import subprocess, sys, time, urllib.request
import config

print("1/3 Demarrage de Docker (Mosquitto, InfluxDB, Grafana)...")
subprocess.run(["docker", "compose", "up", "-d"], check=True)

print("2/3 Attente d'InfluxDB...")
for _ in range(60):
    try:
        urllib.request.urlopen(config.INFLUX_URL + "/health", timeout=2)
        break
    except Exception:
        time.sleep(2)
else:
    sys.exit("InfluxDB ne repond pas. Verifie que Docker Desktop est ouvert.")

print("3/3 Lancement du bridge et du simulateur (Ctrl+C pour tout arreter)")
procs = [
    subprocess.Popen([sys.executable, "bridge_influx.py"]),
    subprocess.Popen([sys.executable, "simulator.py"] + sys.argv[1:]),
]
try:
    for pr in procs:
        pr.wait()
except KeyboardInterrupt:
    pass
finally:
    for pr in procs:
        pr.terminate()
    print("Arrete. (Docker tourne toujours : 'docker compose down' pour l'arreter.)")
