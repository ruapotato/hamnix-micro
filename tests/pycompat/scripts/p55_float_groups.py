# "{:,.2f}", "{:_}" and f"{x:,}" of a float: the group mark between every
# three digits before the point (1234567.891 was 1234567.89: the mark was
# put in for an int only), with the zero fill in groups too.
for v in [1234567.891, -1234567.891, 999.5, 1000.0, 0.5, 123456789012.0, 1e15, -0.0, 12.0, 1234.0]:
    print("{:,.2f}|{:,.0f}|{:,}|{:_.1f}|{:15,.2f}|{:<15,.1f}|{:+,.3f}|{:015,.2f}|{:,g}|{:,.3e}|{:,.1%}".format(v, v, v, v, v, v, v, v, v, v, v))
print("{:,}".format(1234567), "{:_}".format(1234567), "{:,d}".format(-1234), "{:10,}".format(1234567), "{:010,}".format(1234), "{:_x}".format(0xabcdef12), "{:_b}".format(255), f"{1234567.5:,}", f"{12345.678:,.1f}", format(1234567.25, ",.2f"), format(1e6, ","))
print("{:015,.3e}|{:012,.0f}|{:09,.1f}|{:,.2f}|{:,}|{:_.3f}|{:20,.4f}|{:,.0f}|{:,.1f}".format(1234567.0, 5.0, 123.25, float("inf"), float("nan"), 0.0001, 1e18, 999999.5, 999.95))
print("%s" % format(123456.789, ","), f"{1e21:,.0f}", f"{12345678:,.2f}", f"{-1234.5:+,.1f}", f"{1234.5:>12,.1f}|", f"{1234.5:<12,.1f}|", f"{1234.5:^12,.1f}|", f"{1234.5:=+12,.1f}|")
