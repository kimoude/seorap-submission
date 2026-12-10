import csv
from html.parser import HTMLParser
import http.client
from io import BytesIO, StringIO
import ipaddress
from pathlib import Path, PurePosixPath
import re
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from .core import Passage


class Article(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "nav", "footer", "noscript", "head"}:
            self.hidden.append(tag)
        if tag in {"p", "article", "h1", "h2", "li", "br"} and not self.hidden:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.hidden and tag == self.hidden[-1]:
            self.hidden.pop()

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def public_article(url):
    for _ in range(4):
        parsed = urlsplit(url)
        default_port = 443 if parsed.scheme == "https" else 80
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username
                or parsed.password or parsed.port not in {None, default_port}):
            raise ValueError("일반 공개 HTTP 또는 HTTPS 주소만 읽을 수 있습니다.")
        host = parsed.hostname.encode("idna").decode()
        addresses = [entry[4][0] for entry in socket.getaddrinfo(host, default_port, type=socket.SOCK_STREAM)]
        if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
            raise ValueError("공개 웹 주소의 본문만 가져올 수 있습니다.")
        connection = http.client.HTTPConnection(host, default_port, timeout=8)
        try:
            connection.sock = socket.create_connection((addresses[0], default_port), timeout=8)
            if parsed.scheme == "https":
                connection.sock = ssl.create_default_context().wrap_socket(connection.sock, server_hostname=host)
            target = parsed.path or "/"
            if parsed.query:
                target += "?" + parsed.query
            connection.request("GET", target, headers={"User-Agent": "PersonalLibrary/1.0", "Accept-Encoding": "identity"})
            response = connection.getresponse()
            if response.status in {301, 302, 303, 307, 308} and response.getheader("Location"):
                url = urljoin(url, response.getheader("Location"))
                continue
            if response.status != 200 or response.headers.get_content_type() not in {"text/html", "text/plain"}:
                raise ValueError("공개 본문을 확보하지 못했습니다. 링크는 보관했습니다.")
            data = response.read(2_000_001)
            if len(data) > 2_000_000:
                raise ValueError("웹 본문 크기 한도를 초과했습니다.")
            text = data.decode(response.headers.get_content_charset() or "utf-8", errors="replace")
            parser = Article()
            parser.feed(text)
            body = "".join(parser.parts) if response.headers.get_content_type() == "text/html" else text
            return paragraphs(body, "웹 본문")
        except (http.client.HTTPException, LookupError, UnicodeError) as error:
            raise ValueError("웹 본문을 읽지 못했습니다.") from error
        finally:
            connection.close()
    raise ValueError("웹 주소의 이동 횟수 한도를 초과했습니다.")


def paragraphs(text, label):
    lines = [(index, line.strip()) for index, line in enumerate(text.splitlines(), 1) if line.strip()]
    return [Passage(f"{label} {index}", line[offset:offset+2200])
            for index, line in lines[:2500] for offset in range(0, min(len(line), 12000), 2200)]


def local_name(element):
    return element.tag.rsplit("}", 1)[-1]


def xml_text(root, tags):
    return " ".join(node.text.strip() for node in root.iter()
                    if local_name(node) in tags and node.text and node.text.strip())


class Documents:
    def read(self, name, content, url):
        if url:
            host = urlsplit(url).hostname or ""
            if host in {"youtu.be", "youtube.com", "www.youtube.com", "docs.google.com", "drive.google.com"}:
                raise ValueError("링크를 보관했습니다. 자막이나 문서 본문은 파일 또는 텍스트로 추가할 수 있습니다.")
            return public_article(url)
        suffix = Path(name).suffix.lower()
        if suffix in {".txt", ".md", ".csv", ".tsv"}:
            text = decode_text(content)
            if suffix in {".csv", ".tsv"}:
                try:
                    return [Passage(f"행 {n}", " | ".join(row)[:4000])
                            for n, row in enumerate(csv.reader(StringIO(text), delimiter="\t" if suffix == ".tsv" else ","), 1)
                            if n <= 2500]
                except csv.Error as error:
                    raise ValueError("표 형식을 읽을 수 없습니다.") from error
            return paragraphs(text, "줄")
        if suffix in {".docx", ".hwpx", ".pptx", ".xlsx"}:
            return self.office(suffix, content)
        if suffix in {".hwp", ".pdf", ".png", ".jpeg", ".jpg", ".webp", ".tiff", ".bmp", ".gif"}:
            return self.media(suffix, content)
        raise ValueError("이 파일 형식의 본문 추출을 지원하지 않습니다. 지원 형식으로 변환해 추가하세요.")

    @staticmethod
    def office(suffix, content):
        try:
            with ZipFile(BytesIO(content)) as archive:
                entries = archive.infolist()
                if len(entries) > 5000 or sum(e.file_size for e in entries) > 80_000_000:
                    raise ValueError("압축 문서의 내부 크기 한도를 초과했습니다.")

                def read_xml(name):
                    raw = archive.read(name)
                    if len(raw) > 8_000_000 or b"\0" in raw or re.search(br"<!\s*(DOCTYPE|ENTITY)", raw, re.I):
                        raise ValueError("지원하지 않는 XML 형식이 포함된 문서입니다.")
                    return ET.fromstring(raw)

                names = set(archive.namelist())
                if suffix == ".docx":
                    return [Passage(f"문단 {n}", xml_text(node, {"t"})[:6000])
                            for n, node in enumerate(read_xml("word/document.xml").iter(), 1)
                            if local_name(node) == "p"][:2500]
                if suffix == ".xlsx":
                    shared = [xml_text(si, {"t"}) for si in read_xml("xl/sharedStrings.xml")] if "xl/sharedStrings.xml" in names else []
                    rels = {node.attrib["Id"]: node.attrib["Target"] for node in read_xml("xl/_rels/workbook.xml.rels")}
                    output = []
                    for sheet in read_xml("xl/workbook.xml").iter():
                        if local_name(sheet) != "sheet":
                            continue
                        rel_id = next(value for key, value in sheet.attrib.items() if key.endswith("}id"))
                        target = rels[rel_id].lstrip("/")
                        entry = target if target.startswith("xl/") else str(PurePosixPath("xl", target))
                        for row in read_xml(entry).iter():
                            if local_name(row) != "row":
                                continue
                            cells = []
                            for cell in row:
                                value = xml_text(cell, {"v", "t"})
                                if cell.get("t") == "s" and value.isdecimal():
                                    value = shared[int(value)]
                                if value:
                                    cells.append(f'{cell.get("r", "")} {value}')
                            if cells:
                                output.append(Passage(f'{sheet.get("name")} · 행 {row.get("r")}', " | ".join(cells)[:6000]))
                            if len(output) >= 2500:
                                return output
                    return output
                pattern = r"Contents/section(\d+)\.xml" if suffix == ".hwpx" else r"ppt/slides/slide(\d+)\.xml"
                ordered = sorted((int(match[1]), path) for path in names if (match := re.fullmatch(pattern, path)))
                output = []
                for number, path in ordered:
                    view = xml_text(read_xml(path), {"t"})
                    label = f"구역 {number + 1}" if suffix == ".hwpx" else f"슬라이드 {number}"
                    output.extend(Passage(label, view[offset:offset+2200]) for offset in range(0, min(len(view), 66000), 2200))
                return output[:2500]
        except (ET.ParseError, KeyError, StopIteration, IndexError, RuntimeError, BadZipFile) as error:
            raise ValueError("문서가 손상되었거나 암호로 보호되어 있습니다.") from error

    @staticmethod
    def media(suffix, content):
        def call(args):
            try:
                return subprocess.run(args, capture_output=True, check=True, timeout=22).stdout.decode("utf-8", errors="replace")
            except FileNotFoundError as error:
                raise ValueError("본문 추출 도구가 없습니다. Docker 실행 환경을 사용하세요.") from error
            except subprocess.TimeoutExpired as error:
                raise ValueError("본문 추출 시간이 초과됐습니다. 파일을 다시 처리해 보세요.") from error
            except subprocess.CalledProcessError as error:
                details = (error.stderr or b"").lower()
                if suffix == ".pdf" and (b"password" in details or b"encrypted" in details):
                    raise ValueError("암호가 걸린 PDF입니다. 암호가 해제된 파일을 추가하세요.") from error
                if suffix == ".hwp":
                    raise ValueError("HWP 5.x 본문을 읽지 못했습니다. 암호, 문서 손상 또는 구형 형식 여부를 확인하세요.") from error
                raise ValueError("본문 추출 도구가 파일을 읽지 못했습니다. 원본 파일을 확인하세요.") from error

        with TemporaryDirectory() as temp:
            source = Path(temp, "source" + suffix)
            source.write_bytes(content)
            if suffix == ".hwp":
                return paragraphs(call(["hwp5txt", str(source)]), "줄")
            if suffix != ".pdf":
                return paragraphs(call(["tesseract", str(source), "stdout", "-l", "kor+eng"]), "OCR 줄")
            output = []
            text = call(["pdftotext", "-l", "100", "-layout", str(source), "-"])
            pages = text.split("\f")
            if pages and not pages[-1].strip():
                pages.pop()
            for index, page in enumerate(pages, 1):
                if not page.strip() and index <= 12:
                    preview = Path(temp, "page")
                    try:
                        call(["pdftoppm", "-f", str(index), "-l", str(index), "-r", "145", "-singlefile", "-png", str(source), str(preview)])
                        page = call(["tesseract", str(preview.with_suffix(".png")), "stdout", "-l", "kor+eng"])
                    except ValueError:
                        continue
                output.extend(Passage(f"{index}페이지", p.text) for p in paragraphs(page, "줄"))
            return output[:2500]



def decode_text(content):
    encodings = ("utf-16",) if content.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "cp949")
    for encoding in encodings:
        try:
            return content.decode(encoding)
        except UnicodeError:
            continue
    raise ValueError("텍스트 인코딩을 읽을 수 없습니다. UTF-8로 다시 저장해 주세요.")
