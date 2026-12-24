# 단건 역발행 PC 프로그램

자세한 창고 흐름은 [docs/warehouse/README.md](../../docs/warehouse/README.md)를 본다.

기존 오토매치처럼 Windows PC에 설치해 사용합니다.

1. 틸리언 계정으로 로그인합니다. 서버 주소는 `https://my-streamlit-app-2-production.up.railway.app` 입니다.
2. 상품 바코드를 스캔합니다.
3. 서버가 아직 나가지 않은 단건 송장 1건을 고릅니다.
4. 저장된 송장 PDF를 라벨 프린터로 출력합니다.
5. 이지오토 창에 송장번호 Enter, 바코드 Enter 순으로 입력합니다.

합포장 송장은 이 프로그램에서 출력하지 않습니다.

실행:

```
desktop\reverse_issue\run.bat
```

설치형 exe:

```
desktop\reverse_issue\build.bat
```
