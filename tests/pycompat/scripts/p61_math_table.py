# math.gcd, factorial, isclose, expm1, log1p, sinh, cosh, tanh: each was the
# function after it in the module's table (math.gcd was "no such math
# function", math.sinh(1) was log1p(1) = 0.693..., math.expm1(x) was
# isclose's False), since the engine's first day.  And expm1, log1p and
# sinh keep a small argument's digits.
import math
print(math.gcd(12, 18), math.gcd(0, 5), math.gcd(-4, 6), math.gcd(7, 13), math.gcd(), math.gcd(8))
print(math.factorial(0), math.factorial(1), math.factorial(5), math.factorial(20))
print(math.isclose(1.0, 1.0), math.isclose(1.0, 1.0000000001), math.isclose(1.0, 1.001), math.isclose(0.0, 0.0), math.isclose(1e10, 1e10 + 1))
def r(v):
    return "%.13g" % v
print([r(math.expm1(x)) for x in (0.0, 1e-10, 1e-5, 0.5, 1.0, -1.0, 10.0, -40.0, 1e-300)])
print([r(math.log1p(x)) for x in (0.0, 1e-10, 1e-5, 0.5, 1.0, -0.5, 1e10, 1e-300)])
print([r(math.sinh(x)) for x in (0.0, 1e-10, 1e-5, 0.5, 1.0, -1.0, 10.0, -20.0)])
print([r(math.cosh(x)) for x in (0.0, 1e-10, 0.5, 1.0, -1.0, 10.0, -20.0)])
print([r(math.tanh(x)) for x in (0.0, 1e-10, 1e-5, 0.5, 1.0, -1.0, 10.0, -20.0, 50.0)])
print(math.expm1(1e-10) == 1.00000000005e-10, abs(math.log1p(1e-10) - 9.9999999995e-11) < 1e-25, abs(math.sinh(1e-10) - 1e-10) < 1e-25, math.tanh(1e-10) == 1e-10)
try:
    math.log1p(-1.0)
except ValueError:
    print("log1p(-1) ValueError")
print(math.modf(1.5), math.frexp(8.0), math.ldexp(0.5, 4), math.copysign(2.0, -0.0), math.hypot(3, 4))
