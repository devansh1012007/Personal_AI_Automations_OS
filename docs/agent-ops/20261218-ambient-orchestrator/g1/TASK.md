# Task: implement and verify a FizzBuzz module

1. Create `fizzbuzz.py` in this directory with a function `fizzbuzz(n: int) -> str`
   that returns:
   - `"fizzbuzz"` when `n` is divisible by both 3 and 5,
   - `"fizz"` when divisible by 3 only,
   - `"buzz"` when divisible by 5 only,
   - otherwise the decimal string of `n`.
2. Create `test_fizzbuzz.py` in this directory with three plain `assert` checks:
   `fizzbuzz(15) == "fizzbuzz"`, `fizzbuzz(9) == "fizz"`, `fizzbuzz(7) == "7"`,
   and a final `print("ALL OK")` line.
3. Run `python3 test_fizzbuzz.py` and confirm it prints `ALL OK` (exit code 0).
4. Stop. Do not touch anything outside this directory.
