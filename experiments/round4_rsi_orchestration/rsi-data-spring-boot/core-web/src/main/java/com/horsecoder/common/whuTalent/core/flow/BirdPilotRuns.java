package com.horsecoder.common.whuTalent.core.flow;

import cc.eamon.open.flow.config.constants.FlowConstants;
import cc.eamon.open.flow.core.FlowEngine;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

import javax.annotation.PreDestroy;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

@Service
@Profile("local")
@ConditionalOnProperty(name = "rsi.bird-pilot.enabled", havingValue = "true")
public class BirdPilotRuns {
    static final String FLOW = "@cn.edu.whu/FLOW_RSI_N1_N6";
    private static final String MODE = "archived_model_replay";
    private static final String[] STAGES = {"N1", "N2", "N3", "N4", "N5", "N6"};
    private static final long RETENTION_MS = TimeUnit.HOURS.toMillis(1);
    private static final Logger LOG = LoggerFactory.getLogger(BirdPilotRuns.class);

    private final ObjectMapper json;
    private final int sidecarPort;
    private final Map<String, Run> runs = new LinkedHashMap<>();
    private final Map<String, Run> requests = new LinkedHashMap<>();
    private final ThreadLocal<Run> executing = new ThreadLocal<>();
    private final ThreadPoolExecutor workers = new ThreadPoolExecutor(2, 2, 0, TimeUnit.SECONDS,
            new ArrayBlockingQueue<>(4));

    public BirdPilotRuns(ObjectMapper json, @Value("${rsi.bird-pilot.sidecar-port:8771}") int sidecarPort) {
        this.json = json;
        if (sidecarPort < 1 || sidecarPort > 65535) {
            throw new IllegalArgumentException("Invalid BIRD pilot sidecar port");
        }
        this.sidecarPort = sidecarPort;
    }

    synchronized ObjectNode start(String caseId, boolean memory, String requestId) {
        if (!Arrays.asList("D24-0440", "D24-1475").contains(caseId)
                || requestId == null || !requestId.matches("[a-zA-Z0-9-]{1,80}")) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Invalid pilot case or request ID");
        }
        prune();
        Run existing = requests.get(requestId);
        if (existing != null) {
            if (!existing.caseId.equals(caseId) || existing.memory != memory) {
                throw new ResponseStatusException(HttpStatus.CONFLICT, "Request ID already used with different inputs");
            }
            return existing.snapshot();
        }
        if (runs.values().stream().anyMatch(run -> run.finishedAt == 0
                && run.caseId.equals(caseId) && run.memory == memory)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "This case and memory setting are already running");
        }
        if (runs.size() >= 100) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "Pilot run history is full");
        }
        Run run = new Run(caseId, memory, requestId);
        runs.put(run.id, run);
        requests.put(requestId, run);
        workers.execute(() -> execute(run));
        return run.snapshot();
    }

    synchronized ObjectNode status(String id) {
        prune();
        Run run = runs.get(id);
        if (run == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Pilot run not found");
        }
        return run.snapshot();
    }

    private void prune() {
        long before = System.currentTimeMillis() - RETENTION_MS;
        runs.values().removeIf(run -> {
            if (run.finishedAt == 0 || run.finishedAt >= before) {
                return false;
            }
            requests.remove(run.requestId);
            return true;
        });
    }

    @PreDestroy
    void stop() {
        workers.shutdownNow();
    }

    private void execute(Run run) {
        FlowEngine engine = FlowEngine.instance();
        executing.set(run);
        String outcome;
        try {
            engine.register(FlowConstants.SCOPE_DEFAULT, "runId", run.id);
            engine.run(FLOW);
            outcome = (String) engine.retrieveFlowResults(FLOW).get("finalStatus");
            if (!"delivered".equals(outcome) && !"blocked".equals(outcome)) {
                throw new IllegalStateException("Flow did not yield a delivery decision");
            }
        } catch (Exception error) {
            LOG.error("BIRD pilot graph failed for {}", run.id, error);
            run.failGraph();
            return;
        } finally {
            try {
                engine.release();
            } finally {
                executing.remove();
            }
        }

        JsonNode benchmark = null;
        if ("delivered".equals(outcome)) {
            try {
                ObjectNode request = run.sidecarRequest();
                request.put("sql", run.records.get("N4").path("details").path("sql").asText());
                benchmark = post("/internal/benchmark/score", request, 65000);
            } catch (IOException error) {
                LOG.warn("Independent BIRD scoring failed for {}", run.id, error);
                benchmark = json.createObjectNode().put("error", "BENCHMARK_UNAVAILABLE");
            }
        }
        run.finish(outcome, benchmark);
    }

    String advance(String id, String stage, String previous) {
        Run run = executing.get();
        if (run == null || !run.id.equals(id)) {
            throw new IllegalStateException("Pilot stages require the dedicated run entry");
        }
        ObjectNode request = run.claim(stage, previous);
        if (request == null) {
            return "N6".equals(stage) ? "blocked" : "skipped";
        }
        JsonNode result;
        try {
            result = post("/internal/stages/" + stage, request, 20000);
            String status = result.path("status").asText();
            if (!id.equals(result.path("runId").asText()) || !stage.equals(result.path("stage").asText())
                    || !result.path("details").isObject() || (!"done".equals(status) && !"failed".equals(status))
                    || ("N6".equals(stage) && "done".equals(status)
                    && !"delivered".equals(result.path("details").path("outcome").asText()))) {
                throw new IOException("Invalid single-stage response");
            }
        } catch (IOException error) {
            LOG.warn("BIRD pilot stage {} failed for {} ({})", stage, id, error.getMessage());
            result = node("failed", json.createObjectNode().put("error", "PYTHON_STAGE_UNAVAILABLE"));
        }
        String status = result.path("status").asText();
        run.commit(stage, result);
        if ("N6".equals(stage)) {
            return "done".equals(status) ? "delivered" : "blocked";
        }
        return status;
    }

    private JsonNode post(String path, ObjectNode request, int readTimeout) throws IOException {
        byte[] body = json.writeValueAsBytes(request);
        HttpURLConnection connection = (HttpURLConnection) new URL("http", "127.0.0.1", sidecarPort, path)
                .openConnection(Proxy.NO_PROXY);
        try {
            connection.setInstanceFollowRedirects(false);
            connection.setConnectTimeout(3000);
            connection.setReadTimeout(readTimeout);
            connection.setRequestMethod("POST");
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            connection.setFixedLengthStreamingMode(body.length);
            try (OutputStream output = connection.getOutputStream()) {
                output.write(body);
            }
            if (connection.getResponseCode() != 200) {
                throw new IOException("Python HTTP " + connection.getResponseCode());
            }
            try (InputStream input = connection.getInputStream()) {
                JsonNode response = json.readTree(input);
                if (response == null || !response.isObject()) {
                    throw new IOException("Python response is not a JSON object");
                }
                return response;
            }
        } finally {
            connection.disconnect();
        }
    }

    private ObjectNode node(String status, ObjectNode details) {
        ObjectNode node = json.createObjectNode().put("status", status);
        node.set("details", details);
        return node;
    }

    private final class Run {
        private final String id = UUID.randomUUID().toString();
        private final String requestId;
        private final String caseId;
        private final boolean memory;
        private final Map<String, JsonNode> records = new LinkedHashMap<>();
        private int cursor;
        private String current;
        private String failedStage;
        private String status = "running";
        private String error;
        private JsonNode benchmark;
        private volatile long finishedAt;

        private Run(String caseId, boolean memory, String requestId) {
            this.caseId = caseId;
            this.memory = memory;
            this.requestId = requestId;
        }

        private ObjectNode sidecarRequest() {
            return json.createObjectNode().put("runId", id).put("caseId", caseId).put("arm", memory ? "M1" : "B1");
        }

        private synchronized ObjectNode claim(String stage, String previous) {
            if (current != null || cursor >= STAGES.length || !stage.equals(STAGES[cursor])
                    || (cursor > 0 && !records.get(STAGES[cursor - 1]).path("status").asText().equals(previous))) {
                throw new IllegalStateException("Unexpected or duplicate stage: " + stage);
            }
            if (failedStage != null) {
                ObjectNode details = json.createObjectNode().put("failedStage", failedStage);
                if ("N6".equals(stage)) {
                    details.put("outcome", "blocked");
                }
                records.put(stage, node("N6".equals(stage) ? "done" : "skipped", details));
                cursor++;
                return null;
            }
            current = stage;
            ObjectNode request = sidecarRequest();
            ObjectNode prior = request.putObject("prior");
            records.forEach((name, item) -> {
                ObjectNode details = (ObjectNode) item.path("details").deepCopy();
                prior.set(name, details.put("status", item.path("status").asText()));
            });
            return request;
        }

        private synchronized void commit(String stage, JsonNode result) {
            if (!stage.equals(current)) {
                throw new IllegalStateException("Stage commit without a matching claim");
            }
            records.put(stage, result);
            if ("failed".equals(result.path("status").asText())) {
                failedStage = stage;
            }
            cursor++;
            current = null;
        }

        private synchronized void failGraph() {
            if (current != null) {
                records.put(current, node("failed", json.createObjectNode().put("error", "FLOW_ENGINE_FAILED")));
                current = null;
            }
            for (String stage : STAGES) {
                if (!records.containsKey(stage)) {
                    records.put(stage, node("skipped", json.createObjectNode().put("error", "FLOW_ENGINE_FAILED")));
                }
            }
            error = "FLOW_ENGINE_FAILED";
            finish("failed", null);
        }

        private synchronized void finish(String outcome, JsonNode score) {
            this.benchmark = score;
            status = outcome;
            finishedAt = System.currentTimeMillis();
        }

        private synchronized ObjectNode snapshot() {
            ObjectNode response = json.createObjectNode().put("runId", id).put("caseId", caseId)
                    .put("memoryEnabled", memory).put("flowId", FLOW).put("mode", MODE).put("status", status);
            if (error != null) {
                response.put("error", error);
            }
            if (benchmark != null) {
                response.set("benchmark", benchmark);
            }
            ObjectNode stages = response.putObject("stages");
            for (String stage : STAGES) {
                JsonNode result = records.get(stage);
                stages.set(stage, result == null ? node(stage.equals(current) ? "running" : "pending",
                        json.createObjectNode()) : result);
            }
            return response;
        }
    }
}
