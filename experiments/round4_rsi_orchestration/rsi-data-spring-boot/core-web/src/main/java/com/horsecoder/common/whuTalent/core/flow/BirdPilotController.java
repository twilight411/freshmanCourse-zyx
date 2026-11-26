package com.horsecoder.common.whuTalent.core.flow;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.fasterxml.jackson.databind.node.JsonNodeFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

@RestController
@Profile("local")
@ConditionalOnProperty(name = "rsi.bird-pilot.enabled", havingValue = "true")
@RequestMapping("/api/local/bird-workflow/runs")
public class BirdPilotController {
    private final BirdPilotRuns runs;

    public BirdPilotController(BirdPilotRuns runs) {
        this.runs = runs;
    }

    @PostMapping
    public ResponseEntity<ObjectNode> start(@RequestBody JsonNode body,
                                            @RequestHeader(value = "Idempotency-Key", required = false) String requestId) {
        if (body == null || !body.path("caseId").isTextual() || !body.path("memoryEnabled").isBoolean()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "caseId and boolean memoryEnabled are required");
        }
        ObjectNode run = runs.start(body.get("caseId").asText(), body.get("memoryEnabled").asBoolean(), requestId);
        return ResponseEntity.accepted().cacheControl(CacheControl.noStore()).body(run);
    }

    @GetMapping("/{runId}")
    public ResponseEntity<ObjectNode> status(@PathVariable("runId") String runId) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(runs.status(runId));
    }

    @ExceptionHandler(ResponseStatusException.class)
    public ResponseEntity<ObjectNode> rejected(ResponseStatusException error) {
        return ResponseEntity.status(error.getStatus()).cacheControl(CacheControl.noStore())
                .body(JsonNodeFactory.instance.objectNode().put("error", error.getReason()));
    }
}
