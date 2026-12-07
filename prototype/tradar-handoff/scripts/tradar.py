import runpy, sys
sys.path[:0] = [sys.argv.pop(1), sys.argv.pop(1)]  # the stand-in, then tradar's checkout
sys.argv[0] = "tradar"
runpy.run_module("threat_radar.cli", run_name="__main__", alter_sys=True)
