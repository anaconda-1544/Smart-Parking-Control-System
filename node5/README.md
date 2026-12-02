# Node 5: FM 주차 안내 (Pi 3)

Node 1이 입차 승인 시 발행하는 `parking/slot/guide`를 직접 구독한다. Node 3도
같은 토픽을 그대로 사용하며, UART나 기존 노드의 수정은 필요 없다.

```json
{"slot_id":"A1","guide_on":true,"car_num":"12가3456"}
```

안내 문구: **차량번호 3456 은 A1 주차면으로 이동하세요, A1 주차면 입니다**.
발음은 “삼 사 오 육”, “에이 일”처럼 한 글자씩 읽는다. 번호 끝 네 자리만 음성에
포함하며, 시연은 가상 번호만 사용한다. 끝 네 자리가 같은 차량을 이 안내만으로
구분할 수는 없다. 합성은 오프라인이며 외부 TTS 서비스로 번호를 보내지 않는다.

## 전파 없이 확인하기

Raspberry Pi OS에서 저장소 루트 기준:

```bash
sudo apt install espeak-ng
espeak-ng --voices=ko
python3 -m venv .venv-node5
.venv-node5/bin/pip install -r node5/requirements.txt
.venv-node5/bin/python node5/main.py --once 12가3456 A1 --wav guide.wav
# Node 1에서 실제로 배정이 들어올 때마다 guide.wav 갱신:
.venv-node5/bin/python node5/main.py --broker <NODE1_IP> --wav guide.wav
```

`--once`만 주면 텍스트 확인, `--wav`를 주면 음성 저장이다. 브로커 연결 상태와
처리된 주차면은 로그에 나오지만 차량번호는 실시간 로그에 기록하지 않는다.
보존(retained) 메시지, 안내 해제, 잘못된 형식, 최근 같은 차량/주차면의 중복
(45초) 및 대기 중 15초가 지난 안내는 무시한다. QoS 1, 비보존 메시지를 사용하고
이전 세션을 이어받지 않으므로 접속 전에 배정된 안내는 재생하지 않는다.
신뢰된 팀 실습망에서만 사용한다.

단위 테스트: `python -m unittest discover -s node5`. 개발용 의존성
(`requirements-test.txt`) 설치 후 `python tools/test_node5_integration.py`로
로컬 브로커와 실제 Node 1 서버 프로세스부터 WAV까지 검증할 수 있다.

## 허용된 차폐 시험 환경에서만 PiFmRds 사용

공개 프로젝트 [ChristopheJacquet/PiFmRds](https://github.com/ChristopheJacquet/PiFmRds)
의 `pi_fm_rds` 실행 파일을 별도로 사용한다(코드나 바이너리를 이 프로젝트에
포함하지 않음). 대상 Pi 3에서 upstream 문서대로 빌드한다:
`sudo apt install git build-essential libsndfile1-dev`, 소스 복제 후
`git checkout 777f8e52648b88156483d067e24e0b8682abe8c1`로 이 코드에서 확인한
리비전을 선택하고 `src`에서 `make clean && make`. 다른 Pi/아키텍처에서 빌드한 바이너리를
재사용하지 않는다. Pi 3의 실제 보드 및 OS에서 RF 송출은 아직 검증되지 않았다.

**빈 주파수나 짧은 거리만으로 허용되는 것은 아니다.** 공개 안테나를 연결하지
않는다. GPIO의 고조파 때문에 제조사 인증 저출력 송신기와 동일하게 취급할 수
없다. 실제 송출은 담당자와 적용 기준을 확인한 차폐·유선 시험 구성에서만
진행한다. [전파법 제19조·제19조의2](https://law.go.kr/lsLinkCommonInfo.do?lsJoLnkSeq=1029301345)
및 upstream의 주의사항을 참고한다. 일반 교실 시연은 WAV/스피커가 기본이다.

시험 조건 확인 후에만 주파수와 검토한 바이너리 절대 경로를 명시한다.
기본 주파수는 없고, 브로커 클라이언트는 일반 계정으로 실행한다.
`sudo -v`로 현재 터미널의 권한을 미리 확인한다. Node 5 전체를 root로
실행하거나 범용 NOPASSWD 규칙을 추가하지 않는다.
MQTT와 연동해 시험할 때는 격리된 브로커에서 Node 1만 안내 토픽을
발행하도록 제한한다. 처음에는 브로커 없이 `--once`로 확인한다.

```bash
sudo -v
.venv-node5/bin/python node5/main.py --broker "$NODE1_IP" --fm \
  --frequency "$APPROVED_MHZ" --fm-bin "$PIFMRDS_BINARY"
```

필요하면 `--once 12가3456 A1`로 브로커 대신 로컬 시험 메시지를 사용한다.
PiFmRds에 WAV 경로 대신 파이프로 음성을 전달한다. upstream은 파일을 다시 감지만
파이프는 다시 감을 수 없어 EOF에서 종료한다. 제한 시간을 넘기면 SIGTERM으로
정리하고 Node 5를 중단한다. RDS에는 차량번호를 넣지 않는다.

## Pioneer600: OLED, 조이스틱, 부저

[Waveshare 공식 회로도](https://files.waveshare.com/upload/6/62/Pioneer600-Schematic.pdf)의
SSD1306(128×64, SPI0 CE0, BCM16 D/C, BCM19 RESET) 및 PCF8574(I²C1, 0x20)를 사용한다.
전원을 끈 상태에서 보드를 장착한다. Raspberry Pi OS의 `sudo raspi-config`에서 SPI와
I²C를 활성화하고 재부팅한다. 일반 사용자에 SPI/I²C/GPIO 권한이 있어야 한다.

```bash
sudo apt install python3-venv python3-pil python3-spidev python3-rpi.gpio espeak-ng
python3 -m venv --system-site-packages .venv-node5
.venv-node5/bin/pip install -r node5/requirements.txt -r node5/requirements-pioneer600.txt
NODE1_HOST=192.0.2.1  # Node 1의 실제 IP로 변경
.venv-node5/bin/python node5/main.py --broker "$NODE1_HOST" --pioneer600 --wav "$HOME/node5-guide.wav"
```

OLED는 Node 5의 로컬 IPv4(부팅 후 네트워크 연결 시 갱신), 선택 주파수 또는
`FM off`, 마지막 안내 주차면을 표시한다. 번호판은 화면에 표시하지 않는다.
송출 상태는 프로세스 기준이며 실제 전파 수신 여부를 뜻하지 않는다.

* 조이스틱 위/아래: 반복해서 지정한 `--preset` 목록에서 다음/이전 값 선택.
  선택값은 다음 안내부터 사용하며, 전송 중에는 바꾸지 않는다. 재시작하면 초기값으로 돌아온다.
  WAV 모드에서 지정한 프리셋은 `SET`으로 표시되며 실제로 송신하지 않는다.
* 부저: PiFmRds 프로세스로 송출할 때 짧게 두 번. WAV 전용 모드는 전파와 알림음을 모두 끈다.
* FM은 기존의 차폐 시험 옵션(`--fm`, `--fm-bin`, `--frequency`)에
  `--confirm-bench-gpio4`를 추가해 명시적으로 켜야 한다. 주파수 프리셋은 모두 해당 시험에서 허용된 것만 지정한다.
  **Pioneer600의 1-Wire 단자와 PiFmRds가 BCM4를 공유한다.** 1-Wire 단자가 비어 있고
  1-Wire가 비활성인 것을 확인하기 전에는 이 조합을 사용하지 않는다.
  활성 Linux 1-Wire 버스가 감지되면 시작 및 송출을 거부하지만, 소프트웨어는 물리 연결 자체를 확인하지 못한다.
  자동 실행 시에도 새 MQTT 배정이 오기 전에는 송출하지 않는다.

### 전원 켤 때 자동 실행

저장소와 위 가상환경을 `/opt/smart-parking`에 준비한다. 서비스 경로나 계정에
맞춰 수정할 수 있다. `/etc/smart-parking-node5.conf`를 만들고 실제 Node 1 IP를 넣는다.
기본 예시는 **FM을 켜지 않는다**.

```ini
NODE1_HOST=NODE1_IP_HERE
NODE5_OPTIONS="--wav /run/smart-parking-node5/guide.wav"
```

```bash
sudo install -m 644 node5/node5-pioneer600@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now "node5-pioneer600@$(id -un).service"
journalctl -u "node5-pioneer600@$(id -un).service" -f
```

차폐 시험에서만 사용할 경우, 먼저 수동 실행과 권한을 확인한 뒤 위 옵션 파일에 필요한
FM 플래그와 승인된 프리셋을 추가한다. 서비스 전체를 root로 실행하거나 송신 권한을
넓게 허용하지 않는다.
