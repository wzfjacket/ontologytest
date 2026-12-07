-- Synthetic wine dataset; no existing database is dropped or replaced.
SET NAMES utf8mb4;
CREATE DATABASE winetestdb CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE winetestdb;

CREATE TABLE `wine_colors` (
code VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY, name_zh VARCHAR(40) NOT NULL, ontology_iri VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE
) ENGINE=InnoDB COMMENT='颜色枚举，对应 WineColor';

CREATE TABLE `wine_bodies` (
code VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY, name_zh VARCHAR(40) NOT NULL, ontology_iri VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE
) ENGINE=InnoDB COMMENT='酒体枚举，对应 WineBody';

CREATE TABLE `wine_sugars` (
code VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY, name_zh VARCHAR(40) NOT NULL, ontology_iri VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE
) ENGINE=InnoDB COMMENT='甜度枚举，对应 WineSugar';

CREATE TABLE `regions` (
id INT UNSIGNED PRIMARY KEY, entity_key VARCHAR(80) NOT NULL UNIQUE, name_zh VARCHAR(100) NOT NULL, parent_region_id INT UNSIGNED NULL,
region_level ENUM('country','region','district') NOT NULL, ontology_iri VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE, is_synthetic BOOLEAN NOT NULL DEFAULT TRUE,
FOREIGN KEY(parent_region_id) REFERENCES regions(id), CHECK(parent_region_id IS NULL OR parent_region_id <> id), INDEX idx_regions_name(name_zh)
) ENGINE=InnoDB COMMENT='产区及上级区域，对应 Region 和 regionWithin';

CREATE TABLE `wineries` (
id INT UNSIGNED PRIMARY KEY, entity_key VARCHAR(80) NOT NULL UNIQUE, name_zh VARCHAR(100) NOT NULL, home_region_id INT UNSIGNED NOT NULL, founded_year SMALLINT UNSIGNED NOT NULL,
website VARCHAR(255) NOT NULL, ontology_iri VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE, is_synthetic BOOLEAN NOT NULL DEFAULT TRUE, FOREIGN KEY(home_region_id) REFERENCES regions(id), CHECK(founded_year BETWEEN 1600 AND 2026), INDEX idx_wineries_name(name_zh)
) ENGINE=InnoDB COMMENT='酒庄，对应 Winery';

CREATE TABLE `grape_varieties` (
id INT UNSIGNED PRIMARY KEY, entity_key VARCHAR(80) NOT NULL UNIQUE, name_zh VARCHAR(100) NOT NULL, skin_color ENUM('dark','light') NOT NULL, description VARCHAR(255) NOT NULL, ontology_iri VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE, is_synthetic BOOLEAN NOT NULL DEFAULT TRUE
) ENGINE=InnoDB COMMENT='葡萄品种，对应 GrapeVariety';

CREATE TABLE `foods` (
id INT UNSIGNED PRIMARY KEY, entity_key VARCHAR(80) NOT NULL UNIQUE, name_zh VARCHAR(100) NOT NULL, food_type ENUM('Seafood','MeatDish') NOT NULL, description VARCHAR(255) NOT NULL, ontology_iri VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE, is_synthetic BOOLEAN NOT NULL DEFAULT TRUE, INDEX idx_foods_type(food_type)
) ENGINE=InnoDB COMMENT='菜品，对应 Food 及子类';

CREATE TABLE `wines` (
id INT UNSIGNED PRIMARY KEY, entity_key VARCHAR(80) NOT NULL UNIQUE, wine_name VARCHAR(200) NULL, winery_id INT UNSIGNED NULL,
color_code VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NULL, body_code VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NULL, sugar_code VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NULL,
vintage_year SMALLINT UNSIGNED NULL, alcohol_percent DECIMAL(4,1) NULL, bottle_ml SMALLINT UNSIGNED NULL, retail_price_cny DECIMAL(10,2) NULL, stock_bottles INT UNSIGNED NULL,
data_status ENUM('complete','incomplete') NOT NULL, ontology_iri VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE, is_synthetic BOOLEAN NOT NULL DEFAULT TRUE,
FOREIGN KEY(winery_id) REFERENCES wineries(id), FOREIGN KEY(color_code) REFERENCES wine_colors(code), FOREIGN KEY(body_code) REFERENCES wine_bodies(code), FOREIGN KEY(sugar_code) REFERENCES wine_sugars(code),
CHECK(vintage_year IS NULL OR vintage_year BETWEEN 1900 AND 2026), CHECK(alcohol_percent IS NULL OR alcohol_percent BETWEEN 0 AND 25), CHECK(retail_price_cny IS NULL OR retail_price_cny>=0), CHECK(bottle_ml IS NULL OR bottle_ml>0),
CHECK(data_status='incomplete' OR (wine_name IS NOT NULL AND winery_id IS NOT NULL AND color_code IS NOT NULL AND body_code IS NOT NULL AND sugar_code IS NOT NULL AND vintage_year IS NOT NULL AND alcohol_percent IS NOT NULL)),
INDEX idx_wines_filters(color_code,body_code,sugar_code), INDEX idx_wines_vintage(vintage_year), INDEX idx_wines_price(retail_price_cny)
) ENGINE=InnoDB COMMENT='具体年份酒款，对应 Wine';

CREATE TABLE `wine_grapes` (
wine_id INT UNSIGNED NOT NULL, grape_id INT UNSIGNED NOT NULL, blend_percent DECIMAL(5,2) NOT NULL,
PRIMARY KEY(wine_id,grape_id), FOREIGN KEY(wine_id) REFERENCES wines(id), FOREIGN KEY(grape_id) REFERENCES grape_varieties(id), CHECK(blend_percent>0 AND blend_percent<=100)
) ENGINE=InnoDB COMMENT='酒款与葡萄多对多，对应 madeFromGrape';

CREATE TABLE `wine_regions` (
wine_id INT UNSIGNED NOT NULL, region_id INT UNSIGNED NOT NULL, PRIMARY KEY(wine_id,region_id),
FOREIGN KEY(wine_id) REFERENCES wines(id), FOREIGN KEY(region_id) REFERENCES regions(id)
) ENGINE=InnoDB COMMENT='酒款直接产区，对应 hasRegion 的显式事实';

CREATE TABLE `wine_food_pairings` (
wine_id INT UNSIGNED NOT NULL, food_id INT UNSIGNED NOT NULL, pairing_score TINYINT UNSIGNED NOT NULL, notes VARCHAR(255) NOT NULL,
PRIMARY KEY(wine_id,food_id), FOREIGN KEY(wine_id) REFERENCES wines(id), FOREIGN KEY(food_id) REFERENCES foods(id), CHECK(pairing_score BETWEEN 0 AND 100)
) ENGINE=InnoDB COMMENT='酒款与菜品多对多，对应 pairsWellWith';
