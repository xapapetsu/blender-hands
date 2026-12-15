#!/bin/bash
cd /home/claude/full_proj
F='EGL|HIPEW|Read blend|Saved|Fra:|Deprec|use_nodes|^0'
b(){ n=$1; s=$2; echo "== $n"; python3 final2.py 900 work/char_base.blend "$s" work/p6_$n.png 2>&1 | grep -v -E "$F"; python3 render_sheet.py work/p6_$n.blend work/p6_$n.png 2>&1 | grep -E "render [0-9]"; }
b casual '[{"pattern":true,"kind":"jeans","color":[0.11,0.16,0.28]},{"pattern":true,"kind":"tee","color":[0.16,0.17,0.19],"params":{"h":0.01}},{"style":"sneaker"}]'
b active '[{"kind":"leggings"},{"kind":"sports_bra","color":[0.25,0.02,0.04]},{"kind":"socks","color":[0.8,0.8,0.78]},{"style":"runner"}]'
b swim '[{"kind":"swimsuit","color":[0.02,0.05,0.16]},{"style":"slide"}]'
b oversized '[{"pattern":true,"kind":"shorts","fabric":"denim","color":[0.03,0.06,0.13]},{"pattern":true,"kind":"tee","fit":"oversized","color":[0.07,0.08,0.045],"params":{"h":0.011}},{"style":"boot"}]'
b hoodie '[{"pattern":true,"kind":"trousers","params":{"cut":"wide"},"fabric":"twill","color":[0.42,0.38,0.30]},{"pattern":true,"kind":"hoodie","fit":"relaxed","color":[0.32,0.36,0.30],"params":{"frames":90}},{"style":"sneaker"}]'
b skirt '[{"pattern":true,"kind":"skirt","color":[0.45,0.12,0.12],"params":{"length":"midi","shape":"aline"}},{"pattern":true,"kind":"longsleeve","fit":"fitted","color":[0.85,0.83,0.78],"params":{"h":0.011}},{"style":"boot"}]'
echo ALLDONE
