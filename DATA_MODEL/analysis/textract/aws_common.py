"""Shared AWS config for the S3 page fetch and Textract scripts. Credentials come from config/env.prod (git-ignored, never printed).
Required names (placeholders are appended by `python analysis/textract/aws_common.py --init`):
  AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, [AWS_SESSION_TOKEN], AWS_REGION, S3_BUCKET_NAME (main bucket), PROFILE (key prefix, already used by the backend)
Least privilege: s3:GetObject / s3:ListBucket on <PROFILE>/* and textract:AnalyzeDocument. Nothing here writes to S3."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENV = ROOT / "config" / "env.prod"
PLACEHOLDERS = {
    "AWS_ACCESS_KEY_ID": "<AWS_ACCESS_KEY_ID_HERE>",
    "AWS_SECRET_ACCESS_KEY": "<AWS_SECRET_ACCESS_KEY_HERE>",
    "AWS_SESSION_TOKEN": "<AWS_SESSION_TOKEN_HERE_OPTIONAL_LEAVE_AS_IS_IF_NOT_USED>",
    "AWS_REGION": "<AWS_REGION_HERE>",
    "S3_BUCKET_NAME": "<S3_BUCKET_NAME_HERE>",
}


def read_env():
    out = {}
    for line in ENV.read_text(encoding="utf-8-sig").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def is_set(v):
    return bool(v) and not (v.startswith("<") and v.endswith(">"))


def init_placeholders():
    """Append missing AWS names to config/env.prod with placeholder values (existing lines are never changed)."""
    have = read_env()
    text = ENV.read_text(encoding="utf-8-sig")
    add = [f"{k}={v}" for k, v in PLACEHOLDERS.items() if k not in have]
    if not add:
        print("nothing to add: all AWS names already exist in config/env.prod")
        return
    with open(ENV, "a", encoding="utf-8") as f:
        f.write(("" if text.endswith("\n") else "\n") + "# --- AWS (S3 page fetch + Textract), fill in ---\n" + "\n".join(add) + "\n")
    print("added placeholders for:", ", ".join(k for k in PLACEHOLDERS if k not in have))


def settings():
    env = read_env()
    need = ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_REGION", "S3_BUCKET_NAME", "PROFILE"]
    missing = [k for k in need if not is_set(env.get(k, ""))]
    if missing:
        sys.exit("config/env.prod still has placeholders or no value for: " + ", ".join(missing))
    return env


def boto_session(env):
    import boto3
    kw = dict(aws_access_key_id=env["AWS_ACCESS_KEY_ID"], aws_secret_access_key=env["AWS_SECRET_ACCESS_KEY"], region_name=env["AWS_REGION"])
    if is_set(env.get("AWS_SESSION_TOKEN", "")):
        kw["aws_session_token"] = env["AWS_SESSION_TOKEN"]
    return boto3.session.Session(**kw)


def page_key(env, license_key, file_name, page_number):
    """Same convention as the backend (services/s3_key_resolver.py single_page_key)."""
    return f"{env['PROFILE']}/{license_key}/ocr_splitted/{file_name}/page_{int(page_number):05d}.pdf"


if __name__ == "__main__":
    if "--init" in sys.argv:
        init_placeholders()
    else:
        env = read_env()
        print({k: ("set" if is_set(env.get(k, "")) else "MISSING / placeholder") for k in list(PLACEHOLDERS) + ["PROFILE"]})
