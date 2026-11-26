import subprocess
import zipfile


def test_the_wheel_ships_the_cli_and_its_metadata(tmp_path):
    subprocess.run(["uv", "build", "--wheel", "-q", "-o", str(tmp_path)], check=True)
    [wheel] = tmp_path.glob("caught-*.whl")
    archive = zipfile.ZipFile(wheel)
    names = archive.namelist()

    def read(suffix: str) -> str:
        return archive.read(next(n for n in names if n.endswith(suffix))).decode()

    assert "caught/cli.py" in names and "caught/checks.py" in names
    assert not any(n.startswith(("tests/", "bench/", "results/")) for n in names)
    assert "Project-URL: Repository, https://github.com/SanyamWadhwa07/caught" in read("METADATA")
    assert "Requires-Python: >=3.11" in read("METADATA")
    assert "caught = caught.cli:main" in read("entry_points.txt")
