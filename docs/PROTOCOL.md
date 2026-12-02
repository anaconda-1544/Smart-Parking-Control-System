# 노드 간 통신 규약

기준: 팀원이 올린 Node 1 서버와 11주차의 10개 토픽 구조. 본문 JSON은 UTF-8입니다.
제어/입차/정산 메시지는 retained로 발행하지 않습니다. QoS 1 메시지는 중복될 수 있으므로 서버는 중복 입차/정산을 처리합니다.

| 번호 | 토픽 | 방향 | 주요 필드 |
|---|---|---|---|
| 1 | `parking/gate/entry` | 2 → 1 | `car_num`, `timestamp` |
| 2 | `parking/gate/exit` | 2 → 1 | `car_num`, `timestamp` |
| 3 | `parking/gate/control` | 1 → 2 | `cmd`: OPEN/DENY, `reason` |
| 4 | `parking/slot/guide` | 1 → 3, 선택 5 | `slot_id`, `guide_on`, `car_num` |
| 5 | `parking/slot/status` | 3 → 1 | `slot_id`, `status`: EMPTY/OCCUPIED, `distance_cm` |
| 6 | `parking/env/warning` | 3 → 1 | `temp`, `humi`, `is_warning`, `fan_on` |
| 7 | `parking/env/control` | 1 → 3 | `fan_cmd`: ON/OFF/AUTO, `mode`: MANUAL/AUTO |
| 8 | `parking/pay/query` | 4 → 1 | `car_num`: 전체 차량번호 |
| 9 | `parking/pay/response` | 1 → 4 | `car_num`, `found`, `entry_time`, `duration_min`, `fee`, `paid` |
| 10 | `parking/pay/done` | 4 → 1 | `car_num`, `paid_fee`, `timestamp` |

## Node 3

```json
{"slot_id":"A1","status":"OCCUPIED","distance_cm":10.0}
```
```json
{"temp":25.0,"humi":75.0,"is_warning":true,"fan_on":true}
```
```json
{"fan_cmd":"OFF","mode":"MANUAL"}
```
```json
{"slot_id":"A1","guide_on":true,"car_num":"12가3456"}
```

수동 OFF는 고습 상태에서도 우선합니다. `mode=AUTO`를 보내면 자동 제어로 복귀합니다.
센서 오류 확장 메시지는 `status=UNKNOWN`, `distance_cm=null`입니다. Node 1은 이를 빈자리로 계산하지 않습니다.
온습도 측정 실패 시 null을 보내며 정상 수치를 만들어내지 않습니다.
선택적 진단 토픽 `parking/node3/status`의 online/offline LWT는 기존 구현을 유지하며 핵심 10개 토픽과 구분합니다.

## Node 4

```json
{"car_num":"12가3456"}
```
```json
{"car_num":"12가3456","found":true,"entry_time":"10:00","duration_min":1,"fee":1100,"paid":false}
```
```json
{"car_num":"12가3456","paid_fee":1100,"timestamp":"2026-11-17 10:01:00"}
```

기존 서버에는 `parking/node4/payment/result`가 없습니다. Node 4는 `pay/done` 송신 후 `pay/query`를 다시 보내
응답의 `paid=true`를 확인해야 완료를 표시합니다. MQTT 발행 성공/PUBACK만으로 완료를 표시하지 않습니다.
서버는 조회된 요금을 120초 동안 유효하게 유지하고, 이번 통합본에서는 정산 시 그 요금과 일치하는지 확인합니다.
기본 산식은 기존 Node 1과 같은 `1000 + max(1, 경과 분 내림) * 100`원입니다. 실물 결제가 아닌 모의 정산 정책입니다.

키패드는 네 자리만 입력할 수 있으므로 Node 4가 `GET http://<Node1-IP>:8080/api/status`의 활성 세션에서 전체 번호를 찾습니다.
일치 차량이 여러 대면 웹/콘솔 후보 목록에서 사용자가 선택합니다. 차량 목록 HTTP 조회와 정산 MQTT를 분리했습니다.

## 호환성과 한계

- Node 4 내부 `request_id`는 UI 상태 관리용이며 원래 서버가 돌려주는 필드로 가정하지 않습니다.
- 원래 응답에는 요청 ID가 없어 같은 차량에 대한 지연 응답을 완벽하게 구분할 수 없습니다. 현재는 단일 키오스크,
  순차 요청, 전체 번호 일치, retained 응답 거부를 전제로 합니다. 다중 키오스크 운영 전에는 팀 공통 요청 ID 규약이 필요합니다.
- 이번 Node 1 응답의 선택적 `session_id`를 알고 있으면 정산 완료 메시지에도 포함하여 재입차 세션 혼동을 차단합니다.
  기존 서버의 7개 응답 필드만 받아도 Node 4는 동작합니다.
- 센서 보고가 기본 15초 이상 끊기면 Node 1은 UNKNOWN으로 처리합니다. 이때 기존 활성 세션 예약은 지우지 않습니다.
- 브로커 인증 계정을 사용하는 경우 Node 3/4는 `MQTT_USERNAME`과 `MQTT_PASSWORD`를 사용합니다. Node 1/2의 인증 설정은 팀 환경에 맞춰 추가해야 합니다.
