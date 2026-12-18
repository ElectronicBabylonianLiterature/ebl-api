import os
from pathlib import Path
import subprocess

import pytest


@pytest.mark.parametrize("include", [False, True])
@pytest.mark.parametrize("authenticated", [False, True])
def test_pull_media_exclusions(
    tmp_path: Path, include: bool, authenticated: bool
) -> None:
    script = Path(__file__).resolve().parents[3] / "pull-db.sh"
    for tool in ("mongodump", "mongorestore"):
        executable = tmp_path / tool
        executable.write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "$0.args"\n')
        executable.chmod(0o700)
    env = {"PATH": f"{tmp_path}:{os.defpath}"}
    if include:
        env["PULL_DB_INCLUDE_MEDIA"] = "true"
    prompts = [str(tmp_path), "source", "test", "user", "pwd", "target"]
    if authenticated:
        prompts.extend(["test-user", "secret"])
    subprocess.run(
        ["bash", str(script)],
        env=env,
        text=True,
        input="\n".join(prompts) + "\n\n",
        check=True,
    )
    dump = (tmp_path / "mongodump.args").read_text().splitlines()
    restore = (tmp_path / "mongorestore.args").read_text().splitlines()
    for name in ("media.files", "media.chunks", "cropped_sign_images"):
        assert (f"--excludeCollection={name}" in dump) is not include
        assert (f"--nsExclude=*.{name}" in restore) is not include
    assert "--excludeCollection=mediaTiles" in dump
    assert "--nsExclude=*.mediaTiles" in restore
    assert "--excludeCollectionsWithPrefix=thumbnails." in dump
    assert "--nsExclude=*.thumbnails.*" in restore
    assert "--nsExclude=*.photos.*" in restore
    assert "--nsExclude=*.folios.*" in restore
