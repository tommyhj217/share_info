"""가리기. 값은 모두 FAKE."""
import pytest

from history_server.mask import clean

HEX, B64 = "0123456789abcdef" * 2, "Ab1" * 20
SECRETS = [
    ("비밀번호: abcd1234!", "abcd1234"), ("비밀번호는 abcd1234!입니다", "abcd1234"), ("비밀번호는 qwer1234로 바꿨어요", "qwer1234"), ("비번 qwer1234", "qwer1234"),
    ("password: admin", "admin"), ('"password": "p w 1!x"', "p w 1!x"), ("DB_PASSWORD=hunter22", "hunter22"), ("pw = zxcv", "zxcv"), ("| 비밀번호 | fake!pass |", "fake!pass"),
    ("ID/PW: admin / fakepass1", "fakepass1"), ("아이디/비밀번호 = kim / 1234", "1234"), ("mysql --password hunter22", "hunter22"), ("비밀번호: 자전거123!", "123!"),
    (f"api-key: {HEX}", HEX), (f"키 값은 {HEX} 이다", HEX), ("AZURE_OPENAI_API_KEY=FAKEkey123456", "FAKEkey123456"), (f"AccountKey={B64}==", B64),
    ("Authorization: Bearer FAKEtoken12345", "FAKEtoken12345"), ("Cookie: sid=FAKEabc", "FAKEabc"), ("bearer FAKE1234567890ab", "FAKE1234567890ab"),
    ("postgres://app:fakepw@db:5432/x", "fakepw"), ("ghp_" + "a1B2" * 9, "a1B2"), ("tkmcp_" + "x" * 43, "xxxx"), ("eyJhbGciOi.eyJzdWIiOi.c2lnbmF0", "eyJzdWIiOi"),
    ("-----BEGIN PRIVATE KEY-----\nFAKE\n-----END PRIVATE KEY-----", "FAKE"), ("-----BEGIN RSA PRIVATE KEY-----\nFAKEcut", "FAKEcut"),
    (f"값 {B64}", B64), ("토큰: FAKE9876abcd", "FAKE9876abcd"), ("password：ｈｕｎｔｅｒ２２", "hunter22"), ("pass\u200bword: hunter22", "hunter22"),
    ("password: $2b$12$FAKEFAKEhash1", "FAKEhash1"), ("https://hooks.slack.com/services/T0/B0/FAKE", "T0/B0"),
]
PERSONAL = [
    ("900101-1234567", "1234567"), ("9001011234567", "9001011234567"), ("010-1234-5678", "5678"), ("01012345678", "01012345678"), ("+82 10-1234-5678", "5678"), ("010.1234.5678", "5678"),
    ("02-123-4567", "4567"), ("fake.kim@example.com 으로", "fake.kim"), ("4111-1111-1111-1111", "1111"), ("4111111111111111", "4111"), ("계좌번호: 하나 123-456789-01234", "456789"),
    ("여권번호 M12345678", "M12345678"), ("11-22-123456-10", "123456"), ("사번: 123456", "123456"), ("생년월일: 1990-01-02", "1990"), ("집 주소: 어느시 어느동 1-2", "어느동"),
    ("C:\\Users\\fakekim\\work", "fakekim"), ("/home/fakekim/work", "fakekim"),
]
KEEP = [
    "max_tokens=4096 로 둔다", "토큰: 사람별로 발급", "비밀번호: 사내 규칙 참고", "password: ${DB_PASSWORD}", "password=os.environ['PW']", "api_key: <발급받은 키>", "비밀번호는 10자 이상",
    "암호는 AES-256으로 한다", "tokenizer: cl100k_base", "커밋 eb91551a2b3c4d5e6f708192a3b4c5d6e7f80912", "sha256:" + "a1" * 32, "http://10.0.0.5:8080/api", "2026-12-28 09:38:58",
    "부품 번호 ABC-12345-678", "1735689600000", "Authorization: Bearer <token>", "Authorization: Bearer 토큰", "토큰은 90일마다 바꾼다", "token 인증 방식", "pip install starlette==1.11.2", "password is required",
    "src/main/java/com/example/sample/controller/MotorSpeedController2Test.java", "3f2504e0-4f89-11d3-9a0c-0305e82c3301", "시크릿 스캔은 매주", "키: 170cm", "수집 주소. POST 로 받는다", "| `token` | `--tunnel-token-stdin` |", "끊긴 토큰은 401(`WWW-Authenticate: Bearer`)", "`Authorization: Bearer`로 보낸다",
    "비밀번호: `scrypt$n$r$p$<솔트>`로 저장", "비밀번호 ──scrypt(N=2^17,r=8) 로 바꾼다", "ssh -T git@github.com", "fake-user@fake.service", "https://gist.example.com/fake/" + HEX, "LoadCredential=fake-secret:/etc/fake/secret-1",
    "자전거 120rpm, 21kg",
]


@pytest.mark.parametrize("text,secret", SECRETS + PERSONAL)
def test_hidden(text, secret):
    out, n = clean("앞 글 " + text + " 뒤")
    assert secret not in out and "[가림" in out and n >= 1, out
    assert clean(out) == (out, 0)                              # 두 번 해도 같다


@pytest.mark.parametrize("text", KEEP)
def test_kept(text):
    assert clean(text) == (text, 0)


def test_mac_hangul_is_joined():
    import unicodedata
    assert clean(unicodedata.normalize("NFD", "자전거 규칙"))[0] == "자전거 규칙"


def test_masking_twice_is_the_same_as_once():
    """PC 가 가려 보낸 글을 서버가 또 가린다. 두 번째에 바로 뒤의 날짜나 번호까지 지우면 기록이 사라진다."""
    once, n = clean("계좌번호: 하나 123-456789-01234, 2026-12-28 09:38:58")
    assert (once, n) == ("계좌번호: 하나 [가림:계좌], 2026-12-28 09:38:58", 1) and clean(once) == (once, 0)
    firsts = [t for t, _ in SECRETS + PERSONAL]
    for a in firsts:
        for b in firsts + KEEP:
            for between in (" ", ", ", "\n", " | "):
                once = clean(a + between + b)[0]
                assert clean(once) == (once, 0), (a, b)


def test_line_ends_and_control_characters():
    assert clean("가\r\n나\r다\x07라")[0] == "가\n나\n다라"


# 가릴지 말지가 갈리는 바로 그 자리. 하나라도 어긋나면 덜 가리거나, 가리지 않아도 될 글을 지운다
@pytest.mark.parametrize("hide,keep", [
    ("비밀번호는 a1b2c3", "비밀번호는 a1b2c"), ("비밀번호는 abcde1", "비밀번호는 abcdef"), ("비밀번호는 1234-a", "비밀번호는 1234-5"),
    ("password: XabX", 'password: "abc"'), ("password: 가나1!ab", "password: 가나다라마"), ("password: sha256Fake1234", "password: sha256Fake123"),
    ("api_key: abcd1234", "api_key: abc1234"), ("api_key: ABCD1234", "api_key: 12345678"), ("api_key: abcdefghijklmnopqrst", "api_key: abcdefghijklmnopqrs"), ("api_key: XabcdeX1", 'api_key: "abc123"'),
    ("a" * 18 + "B" * 18 + "1234", "a" * 18 + "B" * 19 + "123"), ("a" * 40 + "B1234", "A" * 40 + "B1234"), ("a1B2/" * 2 + "a1B2" * 8, "a1B2/" * 3 + "a1B2" * 7), ("a1B2/" * 3 + "a1B2" * 11 + "a", "a1B2/" * 4 + "a1B2" * 11),
    ("901201-1234567", "901301-1234567"), ("000229-3234567", "900132-1234567"),
    ("4111-1111-1111-1111", "4111-1111-1111-1112"), ("5555 5555 5555 4444", "1111-1111-1111-1117"), ("378282246310005", "378282246310006"),
])
def test_edges(hide, keep):
    out, n = clean("앞 " + hide)
    assert n == 1 and out.endswith("]") and out.count("[가림:") == 1 and "XX" not in out
    assert clean("앞 " + keep) == ("앞 " + keep, 0)
