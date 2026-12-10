# 서랍 Tailscale 시작과 중단

기본 실행에는 기존 `docker compose up -d --build --wait`를 사용한다. 원격 접속을 활성화할 때 다음 절차를 따른다.

1. Windows와 스마트폰 또는 노트북을 같은 tailnet에 등록한다. 노드의 전체 DNS 이름과 승인 사용자의 로그인 계정을 확인한다. MagicDNS, HTTPS 인증서, 해당 노드의 HTTPS 포트에 대한 접근 정책을 설정한다. `tailscale serve status`와 `tailscale funnel status`로 기존 설정과 포트 충돌을 확인한다.
2. 기존 데이터의 일관 백업 및 복원 확인 후 프로젝트 폴더의 PowerShell에서 실제 설정값으로 실행한다.

```powershell
$env:LIBRARY_REMOTE_ORIGIN = 'https://drawer.example.ts.net'
$env:LIBRARY_REMOTE_USER = 'owner@example.com'
docker compose -f compose.yaml -f compose.tailscale.yaml up -d --build --wait
tailscale serve --bg --https=443 http://127.0.0.1:8766
tailscale serve status
```

주소는 Serve의 실제 HTTPS 출처와 정확히 같아야 한다. 경로와 끝 슬래시는 입력하지 않는다. 다른 HTTPS 포트를 사용하면 기본 포트 443을 제외하고 출처에 포함한다. Windows 포트 8766을 바꾸면 `LIBRARY_REMOTE_HOST_PORT`와 Serve 대상 포트를 함께 변경한다.

3. LTE/5G의 승인 기기에서 HTTPS 주소로 열고 검색, 쓰기, 원본 다운로드를 확인한다. VPN을 끈 기기와 다른 계정에서도 접속이 거부되는지 확인한다. 403이 나오면 HTTPS 주소의 Host와 Serve가 전달한 승인 계정이 설정값과 일치하는지 확인한다. ChatGPT 연결 관리는 기존 Windows 로컬 주소에서 한다.
4. 원격 전용 443을 중단하려면 `tailscale serve --https=443 off`를 실행한다. 원격 리스너도 제거하려면 `docker compose -f compose.yaml up -d --wait`로 돌아간다.
