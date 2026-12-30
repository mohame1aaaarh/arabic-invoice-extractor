import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("STORAGE_DIR", tempfile.mkdtemp(prefix="invtest-"))
os.environ.setdefault("EXTRACT_CONFIG", "vlm")
