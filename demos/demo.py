def area(w, h):
    return w * h

total = 0
for i in range(5):
    total = total + area(i, 2)
print("total", total)
if total > 10:
    print("big")
elif total > 5:
    print("mid")
else:
    print("small")
print(7 // 2)
