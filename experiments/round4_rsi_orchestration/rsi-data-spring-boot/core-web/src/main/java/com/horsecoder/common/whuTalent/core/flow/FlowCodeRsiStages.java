package com.horsecoder.common.whuTalent.core.flow;

import cc.eamon.open.flow.core.FlowEngine;
import cc.eamon.open.flow.core.stereotype.Flow;
import cc.eamon.open.flow.spring.FlowComponent;
import org.springframework.beans.factory.ObjectProvider;

@FlowComponent
public class FlowCodeRsiStages {
    private final ObjectProvider<BirdPilotRuns> pilot;

    public FlowCodeRsiStages(ObjectProvider<BirdPilotRuns> pilot) {
        this.pilot = pilot;
    }

    @Flow("FLOW_CODE_RSI_N1")
    public void n1(String runId) {
        advance(runId, "N1", null, "n1Status");
    }

    @Flow("FLOW_CODE_RSI_N2")
    public void n2(String runId, String n1Status) {
        advance(runId, "N2", n1Status, "n2Status");
    }

    @Flow("FLOW_CODE_RSI_N3")
    public void n3(String runId, String n2Status) {
        advance(runId, "N3", n2Status, "n3Status");
    }

    @Flow("FLOW_CODE_RSI_N4")
    public void n4(String runId, String n3Status) {
        advance(runId, "N4", n3Status, "n4Status");
    }

    @Flow("FLOW_CODE_RSI_N5")
    public void n5(String runId, String n4Status) {
        advance(runId, "N5", n4Status, "n5Status");
    }

    @Flow("FLOW_CODE_RSI_N6")
    public void n6(String runId, String n5Status) {
        advance(runId, "N6", n5Status, "finalStatus");
    }

    private void advance(String runId, String stage, String previous, String output) {
        String status = pilot.getObject().advance(runId, stage, previous);
        FlowEngine.instance().register(output, status);
    }
}
