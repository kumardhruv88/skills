# Fixture reference solutions

Fixed versions of the apps in [`fixtures/`](../../../../fixtures/). They live here, outside `fixtures/`, so an
agent being evaluated on a fixture can't read the answer. `test_fixtures.py` proves every `check.py` fails
on the vulnerable app and passes on the matching solution: the checks measure the fix, not the file name.
