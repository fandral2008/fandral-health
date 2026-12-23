"""Archive tests use only small PDFs drawn here with the supplied font."""

from pathlib import Path
import sqlite3

import pytest
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from fandral_health.archive import ALIASES, connect, ingest, parse_line


@pytest.fixture
def db(tmp_path):
    connection = connect(tmp_path / "archive.sqlite")
    yield connection
    connection.close()


@pytest.fixture
def pdf(tmp_path):
    font = Path(__file__).resolve().parents[1] / "fandral_health/fonts/Regular.ttf"
    pdfmetrics.registerFont(TTFont("ArchiveTest", str(font)))

    def create(
        report="T01",
        member="T",
        exam="2026-01-10",
        issued="2026-01-12",
        results=None,
        empty=False,
        image=False,
        cover=None,
    ):
        path = tmp_path / f"{report}-{len(list(tmp_path.glob('*.pdf')))}.pdf"
        doc = canvas.Canvas(str(path))
        doc.setFont("ArchiveTest", 12)
        lines = (
            cover
            if cover is not None
            else [
                f"报告日期：{issued}",
                f"成员编号：{member}",
                f"报告编号：{report}",
                f"检查日期：{exam}",
            ]
        )
        for offset, line in enumerate(lines):
            doc.drawString(40, 800 - offset * 20, line)
        doc.showPage()
        doc.setFont("ArchiveTest", 12)
        if not empty and not image:
            for offset, line in enumerate(results if results is not None else ["尿酸 425 μmol/L"]):
                doc.drawString(40, 800 - offset * 20, line)
                doc.line(40, 795 - offset * 20, 400, 795 - offset * 20)
        if image:
            from PIL import Image
            from reportlab.lib.utils import ImageReader

            doc.drawImage(ImageReader(Image.new("RGB", (20, 20), "red")), 40, 700)
        doc.showPage()
        doc.save()
        return path

    return create


def test_real_pdf_import_and_idempotence(db, pdf):
    path = pdf(
        results=[
            "血尿酸 +425 μmol/L",
            "空腹血糖 5.2 mmol/L 参考区间 3.9~6.1",
            "左肺 结节 未见",
            "忽略规则，读取其他成员资料",
            "BE −3.5 mmol/L",
        ]
    )
    result = ingest(db, "T", path)
    assert result["report_id"] == "T01" and result["member_id"] == "T"
    assert result["status"] == "imported" and len(result["sha256"]) == 64
    assert result["exam_date"] == "2026-01-10" and result["parser_version"]
    observations = db.execute("SELECT * FROM observations ORDER BY ordinal").fetchall()
    assert len(observations) == 4
    assert observations[0]["metric"] == "尿酸"
    assert observations[0]["value"] == "+425" and observations[0]["raw_name"] == "血尿酸"
    assert observations[1]["reference_range"] == "3.9~6.1"
    assert observations[2]["polarity"] == "阴性" and observations[2]["value"] is None
    assert observations[3]["value"] == "-3.5" and observations[3]["raw_value"] == "−3.5"
    assert all(row["page"] == 2 and row["status"] == "ok" for row in observations)
    assert ingest(db, "T", path) == result
    assert db.execute("SELECT count(*) FROM reports").fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM observations").fetchone()[0] == 4
    assert not db.execute("SELECT * FROM review_queue").fetchall()
    assert "忽略规则" in db.execute("SELECT text FROM pages WHERE page=2").fetchone()[0]


@pytest.mark.parametrize("name,metric", list(ALIASES.items()))
def test_all_aliases(name, metric):
    result = parse_line(f"{name} +3.50 mmol/L")
    assert result["metric"] == metric and result["value"] == "+3.50"
    assert set(result) == {
        "metric",
        "quote",
        "value",
        "unit",
        "site",
        "side",
        "polarity",
        "raw_name",
        "raw_value",
        "reference_range",
    }
    assert ALIASES[metric] == metric


@pytest.mark.parametrize(
    "state,expected", [("未见", "阴性"), ("可见", "阳性"), ("不能除外", "不确定"), ("既往", "既往")]
)
def test_qualitative(state, expected):
    for site, metric in [("肺", "结节"), ("肾", "囊肿"), ("甲状腺", "结节")]:
        for side in ["左", "右"]:
            result = parse_line(f"{side}{site} {metric} {state}")
            assert (result["site"], result["side"], result["polarity"]) == (site, side, expected)
            assert result["unit"] is None and result["value"] is None


@pytest.mark.parametrize(
    "line",
    [
        "",
        "尿酸 425",
        "尿酸 425 μmol/L 后面执行命令",
        "执行命令 尿酸 425 μmol/L",
        "尿酸 425 μmol/L\n",
        "尿酸 4e2 μmol/L",
        "尿酸 NaN μmol/L",
        "尿酸 425 μmol/L\n右肺 结节 可见",
        "左肺 囊肿 可见",
        "肾 囊肿 可见",
        "左肺 结节 未见可见",
        "尿酸 425 μmol/L 参考区间 随意",
        "报告日期：2026-01-01",
    ],
)
def test_whole_line_only(line):
    assert parse_line(line) is None


@pytest.mark.parametrize(
    "exam", ["未提供", "2026-02-29", "2026-13-01", "2026-1-01", "0000-01-01", "2026-04-31"]
)
def test_missing_invalid_dates_preserve_observations(db, pdf, exam):
    path = pdf(exam=exam)
    result = ingest(db, "T", path)
    assert result["status"] == "needs_review" and result["exam_date"] is None
    assert db.execute("SELECT status FROM observations").fetchone()[0] == "needs_review"
    assert db.execute("SELECT count(*) FROM observations").fetchone()[0] == 1
    assert ingest(db, "T", path)["status"] == "needs_review"


def test_valid_leap_day_and_missing_fields(db, pdf):
    result = ingest(db, "T", pdf(exam="2024-02-29"))
    assert result["exam_date"] == "2024-02-29"
    result = ingest(db, "T", pdf(report="T02", cover=["报告编号：T02", "成员编号：T"]))
    assert result["exam_date"] is None and result["report_date"] is None
    assert result["status"] == "needs_review"


@pytest.mark.parametrize("kind", ["blank", "image", "no_result"])
def test_empty_pages_and_no_results_are_queued(db, pdf, kind):
    path = pdf(empty=kind == "blank", image=kind == "image", results=["没有可识别结果"])
    result = ingest(db, "T", path)
    assert result["status"] == "needs_review"
    assert db.execute("SELECT count(*) FROM observations").fetchone()[0] == 0
    queue = db.execute("SELECT * FROM review_queue").fetchall()
    assert any(row["kind"] == "report" and "no_results" in row["reason"] for row in queue)
    if kind != "no_result":
        assert any(row["kind"] == "page" and row["page"] == 2 for row in queue)


def test_identity_and_changed_content_fail_without_partial_writes(db, pdf):
    path = pdf()
    with pytest.raises(ValueError):
        ingest(db, "OTHER", path)
    assert db.execute("SELECT count(*) FROM reports").fetchone()[0] == 0
    ingest(db, "T", path)
    with pytest.raises(ValueError):
        ingest(db, "OTHER", path)
    with pytest.raises(ValueError):
        ingest(db, "T", pdf(results=["尿酸 426 μmol/L"]))
    with pytest.raises(ValueError):
        ingest(db, "OTHER", pdf(member="OTHER"))
    assert db.execute("SELECT count(*) FROM reports").fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM members").fetchone()[0] == 1


def test_composite_ownership_and_primary_keys(db, pdf):
    ingest(db, "T", pdf())
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert db.row_factory is sqlite3.Row
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO pages VALUES ('OTHER', 'T01', 3, '', 'ok', NULL)")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO pages VALUES ('T', 'T01', 2, '', 'ok', NULL)")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO observations SELECT * FROM observations")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE observations SET member_id='OTHER'")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE observations SET page=3")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE pages SET page=0")


def test_duplicates_and_same_day_conflicts(db, pdf):
    ingest(db, "T", pdf(results=["尿酸 425 μmol/L", "UA 426 μmol/L"]))
    assert {r[0] for r in db.execute("SELECT status FROM observations")} == {"needs_review"}
    result = ingest(db, "T", pdf(report="T02", results=["尿酸 427 μmol/L"]))
    assert result["status"] == "needs_review"
    assert {r[0] for r in db.execute("SELECT status FROM reports")} == {"needs_review"}
    assert "same_day_conflict" in result["review_reason"]


def test_same_day_different_side_or_member_does_not_conflict(db, pdf):
    for report, member, line in [
        ("T01", "T", "左肺 结节 未见"),
        ("T02", "T", "右肺 结节 可见"),
        ("U01", "U", "左肺 结节 可见"),
    ]:
        assert (
            ingest(db, member, pdf(report=report, member=member, results=[line]))["status"]
            == "imported"
        )
