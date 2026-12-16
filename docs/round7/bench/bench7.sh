cd /home/claude/full_proj
B=r7/bench
run(){ timeout 3000 python3 r7/bench7.py "$2" $B/$1 > $B/$1.log 2>&1; }
run b1_tee_jeans '[{"pg":{"kind":"jeans","fit":"regular","color":[0.03,0.06,0.14]}},{"pg":{"kind":"tee","fit":"regular","color":[0.16,0.17,0.19]}},{"shoes":{"style":"sneaker"}}]'
run b2_oversized_shorts '[{"pg":{"kind":"shorts","fit":"relaxed","color":[0.03,0.06,0.13]}},{"pg":{"kind":"tee","fit":"oversized","color":[0.07,0.08,0.045]}},{"shoes":{"style":"boot"}}]'
run b3_sweatshirt_skirt '[{"pg":{"kind":"skirt","fit":"regular","color":[0.55,0.2,0.28],"params":{"length":"midi","shape":"aline"}}},{"pg":{"kind":"sweatshirt","fit":"regular","color":[0.66,0.66,0.64]}},{"shoes":{"style":"sneaker"}}]'
run b4_hoodie_sweatpants '[{"pg":{"kind":"trousers","fit":"regular","fabric":"fleece","color":[0.09,0.09,0.1],"params":{"cut":"relaxed"}}},{"pg":{"kind":"hoodie","fit":"relaxed","color":[0.12,0.13,0.16]}},{"shoes":{"style":"sneaker"}}]'
run b5_athletic '[{"g":{"kind":"leggings","color":[0.03,0.03,0.035]}},{"g":{"kind":"sports_bra","color":[0.25,0.02,0.04]}},{"g":{"kind":"socks","color":[0.8,0.8,0.78]}},{"shoes":{"style":"runner"}}]'
run b6_swimsuit '[{"g":{"kind":"swimsuit","color":[0.02,0.05,0.16]}},{"shoes":{"style":"slide"}}]'
run n7_shirt_trousers '[{"pg":{"kind":"trousers","fit":"regular","fabric":"wool_suiting","color":[0.02,0.025,0.05],"params":{"cut":"straight"}}},{"pg":{"kind":"shirt","fit":"regular","fabric":"poplin","color":[0.6,0.62,0.66]}},{"shoes":{"style":"boot"}}]'
run n8_jacket_shirt_jeans '[{"pg":{"kind":"jeans","fit":"regular","color":[0.03,0.06,0.14],"params":{"cut":"straight"}}},{"pg":{"kind":"shirt","fit":"regular","fabric":"poplin","color":[0.45,0.55,0.68]}},{"pg":{"kind":"jacket","fit":"fitted","color":[0.035,0.022,0.016],"params":{"h":0.014,"max_quality":28}}},{"shoes":{"style":"boot"}}]'
run n9_summer_dress '[{"pg":{"kind":"dress","fit":"regular","color":[0.6,0.42,0.25]}},{"shoes":{"style":"slide"}}]'
echo ALL > $B/ALL.done
