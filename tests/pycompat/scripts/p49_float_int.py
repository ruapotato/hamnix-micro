# A float too large for an int: an error or the right float, never a
# wrapped number (round(1e300) was -9223372036854775808, 1e300 // 1 was
# -9.223372036854776e+18).
import math
# hamsh's integers are 64-bit (OverflowError); CPython's are not
def big(text, least):
    try:
        v = eval(text)
        print(text, v >= least or v <= -least)
    except OverflowError:
        print(text, True)
for t in ["int(1e300)", "round(1e300)", "round(9.3e18)", "round(-9.3e18)", "math.floor(1e300)",
          "math.ceil(1e19)", "math.trunc(-1e19)", "int('%d' % 1e30)", "int('%i' % -1e30)",
          "(1e300).as_integer_ratio()[0]"]:
    big(t, 9.2e18)
print(1e300 // 1 == 1e300, -1e300 // 1 == -1e300, divmod(1e300, 1), 1e300 // 7.0 > 1.4e299, 1e19 // 1,
      -7.5 // 2, 7.5 // -2, (1e300).is_integer(), "%d" % 3.99, "%d" % -3.99,
      round(4503599627370497.0), math.floor(-4503599627370497.0), int(-9223372036854775808.0),
      math.floor(9.2e18), round(2.5), round(-3.5), math.floor(-0.5), math.ceil(-0.5))
