# Contributing / Вклад в проект

Issues and pull requests in English or Russian are welcome.

1. Reproduce in a minimal environment. Record Android API, Termux ABI and
   versions, but anonymize all unique device and account data.
2. Keep SSH and the dashboard private by design. Do not add root, firmware
   flashing, public listeners, telemetry or mandatory external service keys.
3. Add a regression test for behavior changes. Run:

   ```bash
   PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
   python3 tools/build_release.py
   ```

4. Clearly distinguish tests using mock Android commands from tests on a real
   device. Include limitations and any manual acceptance test results.
5. Keep source files and test fixtures free of credentials and local data.

Changes are accepted under the license in LICENSE. Do not submit confidential
or third-party code that you are not allowed to share.
