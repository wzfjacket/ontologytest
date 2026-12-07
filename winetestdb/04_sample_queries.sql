USE winetestdb;

-- 哪些酒是红葡萄酒？
SELECT id FROM wines WHERE color_code='Red' ORDER BY id;

-- 哪些酒的产区位于法国（包含下级产区）？
SELECT DISTINCT wine_id AS id FROM v_wine_regions_resolved WHERE region_id=1 ORDER BY id;

-- 学习酒庄生产哪些酒？
SELECT id FROM wines WHERE winery_id=1 ORDER BY id;

-- 哪些酒已记录了海鲜搭配？
SELECT DISTINCT p.wine_id AS id FROM wine_food_pairings p JOIN foods f ON f.id=p.food_id WHERE f.food_type='Seafood' ORDER BY id;

-- 法国的饱满酒体红酒有哪些？
SELECT w.id FROM wines w WHERE w.color_code='Red' AND w.body_code='Full' AND EXISTS(SELECT 1 FROM v_wine_regions_resolved r WHERE r.wine_id=w.id AND r.region_id=1) ORDER BY w.id;

-- 哪些酒缺少业务资料？
SELECT id FROM wines WHERE data_status='incomplete' ORDER BY id;

-- 有哪些300元以下且库存至少100瓶的干型红酒？
SELECT id FROM wines WHERE color_code='Red' AND sugar_code='Dry' AND retail_price_cny<300 AND stock_bottles>=100 ORDER BY id;