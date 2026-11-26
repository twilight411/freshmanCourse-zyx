package com.horsecoder.common.whuTalent.core.local;

import java.util.LinkedHashMap;
import java.util.Map;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@Profile("local")
@ConditionalOnProperty(name = "rsi.local.bird.enabled", havingValue = "true")
@RestController
public class BirdSummaryController {
  private final JdbcTemplate jdbc;

  public BirdSummaryController(JdbcTemplate jdbc) {
    this.jdbc = jdbc;
  }

  @GetMapping("/api/local/bird/summary")
  public Map<String, Object> summary() {
    return jdbc.queryForObject(
        "SELECT COUNT(*) AS school_records, COUNT(DISTINCT County) AS counties FROM schools",
        (row, rowNumber) -> {
          Map<String, Object> response = new LinkedHashMap<>();
          response.put("dataset", "BIRD Dev");
          response.put("database", "california_schools");
          response.put("schoolRecords", row.getLong("school_records"));
          response.put("counties", row.getLong("counties"));
          return response;
        });
  }
}
