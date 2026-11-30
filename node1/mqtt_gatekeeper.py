import re
import subprocess

PATTERN = re.compile(r"\[UFW BLOCK\].*?\bSRC=(\d+\.\d+\.\d+\.\d+)\b.*?\bDPT=1883\b")

def main():
    print("[MQTT Gatekeeper] 1883 포트 미승인 기기 감시 중... (종료: Ctrl+C)")
    proc = subprocess.Popen(
        ["journalctl", "-k", "-f", "-n", "0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        bufsize=1,
    )
    handled = set()
    try:
        for line in proc.stdout:
            m = PATTERN.search(line)
            if not m:
                continue
            ip = m.group(1)
            if ip.startswith("127.") or ip in handled:
                continue
            handled.add(ip)
            print(f"\n[보안 감지] 새 기기({ip})가 MQTT(1883) 접속을 시도했습니다.")
            ans = input("허용하시겠습니까? (y=계속 허용 / n=차단 유지): ").strip().lower()
            if ans in ("y", "yes"):
                subprocess.run(
                    ["ufw", "insert", "1", "allow", "from", ip, "to", "any", "port", "1883", "proto", "tcp"],
                    check=True,
                )
                print(f"[허용 완료] {ip} -> 앞으로 1883 통신 계속 허용됩니다.")
            else:
                print(f"[차단 유지] {ip} 는 계속 차단됩니다.")
    except KeyboardInterrupt:
        print("\n[MQTT Gatekeeper] 종료")
    finally:
        proc.terminate()

if __name__ == "__main__":
    main()
