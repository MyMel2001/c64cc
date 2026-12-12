let total = 0;
for (let i = 0; i < 10; i++) {
  total = total + i * i;
}
console.log("sum", total);
let avg = total / 4;
console.log(avg);
if (total === 285) { console.log("ok"); } else { console.log("bad"); }
