# Nhãn tự xem video: xe theo lượt, áo theo người (rider index trong thư mục dump)
VEH = {
 "jn8": {1: "xe_dien", 2: "xe_dien"},
 "jyb": {1: "xe_dien", 2: "xe_dien", 3: "xe_dien"},
 "jzw": {1: "xe_dien", 2: "xe_dien", 3: "xe_dien", 4: "xe_dien"},
 "kam4": {1: "xe_dien", 2: "xe_dap", 3: "xe_may", 4: "xe_dien", 5: "xe_dien"},
 "qwx": {1: "xe_dien", 2: "xe_dap", 3: "xe_may"},
}
UNI = {  # (video, visit, rider) -> lớp; None = bỏ (không rõ)
 ("jn8", 1, 0): "khong_dong_phuc", ("jn8", 1, 1): "khong_dong_phuc",
 ("jn8", 2, 0): "dong_phuc_mua_dong", ("jn8", 2, 1): "dong_phuc_mua_dong", ("jn8", 3, 0): "dong_phuc_mua_dong",
 ("jyb", 1, 0): "ao_doan", ("jyb", 1, 1): "ao_doan", ("jyb", 2, 0): "ao_doan", ("jyb", 3, 0): "khong_dong_phuc",
 ("jzw", 1, 0): "ao_doan", ("jzw", 2, 0): "ao_the_duc", ("jzw", 3, 0): "ao_the_duc", ("jzw", 4, 0): "ao_the_duc",
 ("kam4", 1, 0): "dong_phuc_mua_dong", ("kam4", 1, 1): "ao_doan", ("kam4", 2, 0): "ao_doan", ("kam4", 3, 0): "khong_dong_phuc",
 ("kam4", 4, 0): "ao_doan", ("kam4", 4, 1): "dong_phuc_mua_dong", ("kam4", 5, 0): "dong_phuc_mua_dong", ("kam4", 5, 1): "dong_phuc_mua_dong",
 ("qwx", 1, 0): "dong_phuc_mua_dong", ("qwx", 1, 1): "ao_doan", ("qwx", 2, 0): "ao_doan",
 ("qwx", 3, 0): "khong_dong_phuc", ("qwx", 3, 1): "khong_dong_phuc",
}

# Mũ bảo hiểm theo lượt (mọi người trên xe cùng trạng thái trong các video này): on / off
HELM = {
 "jn8": {1: "on", 2: "on"},
 "jyb": {1: "on", 2: "on", 3: "on"},
 "jzw": {1: "on", 2: "on", 3: "on", 4: "on"},
 "kam4": {1: "on", 2: "off", 3: "off", 4: "on", 5: "on"},
 "qwx": {1: "on", 2: "off", 3: "off"},
 "demo1": {1: "on", 2: "on"},
}
VEH["demo1"] = {1: "xe_dien", 2: "xe_dien"}

# Video bổ sung 27/10: demo1 (2 lượt, 4 người đồng phục mùa đông), demo3 (Honda Wave xe số).
# demo2 (xe kiểu Vespa chưa rõ xăng/điện, áo phông trắng) và video1 (bản khác của kam4) chỉ dùng để kiểm tra, không đưa vào học.
UNI.update({("demo1", 1, 0): "dong_phuc_mua_dong", ("demo1", 1, 1): "dong_phuc_mua_dong",
            ("demo1", 2, 0): "dong_phuc_mua_dong", ("demo1", 2, 1): "dong_phuc_mua_dong",
            ("demo3", 1, 0): "dong_phuc_mua_dong"})
VEH["demo3"] = {1: "xe_may"}

# testfinal (data/videos/20261027-095905_testfinal.mp4, crops/tf): 4 lượt xe điện (lượt 1 xe đạp điện đỏ có giỏ;
# lượt 2, 4 xe điện dáng Vespa). Lượt 1 áo phông cộc xanh than = thường phục (trước bị nhận là áo đoàn).
VEH["tf"] = {1: "xe_dien", 2: "xe_dien", 3: "xe_dien", 4: "xe_dien"}
UNI.update({("tf", 1, 0): "khong_dong_phuc", ("tf", 2, 0): "dong_phuc_mua_dong", ("tf", 3, 0): "dong_phuc_mua_dong",
            ("tf", 4, 0): "dong_phuc_mua_dong", ("tf", 4, 1): "dong_phuc_mua_dong"})
