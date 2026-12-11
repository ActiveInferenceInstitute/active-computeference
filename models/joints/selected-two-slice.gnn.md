## GNNSection
FiniteRegimeComposition

## GNNVersionAndFlags
GNN v1.1

## ModelName
selected-stack-two-slice — explicit finite-regime GNN frontend

## ModelAnnotation
Authored full selected-query product law at two per-population observation indices. Mathematical binary inputs only; no native observations, global physical clock, causal identification or qualification.

The static regime and conditional component product are authored assumptions. Every child law and numerical parameter is defined by a separately bound GNN. Contexts and observations are supplied data; context allocation is not generated. This batch joint has no common physical clock or native execution claim. The explicit adapter checks this graph and compiles it to CompositionSpec; equation text is never evaluated.

## StateSpaceBlock
rho[1,type=float]
z[1,type=int]
x_0[1,type=float]
y_0[1,type=int]
x_1[2,type=float]
y_1[2,type=int]
c_1[2,type=int]
x_2[2,type=float]
y_2[2,type=int]
c_2[2,type=int]
x_3[1,type=float]
y_3[1,type=int]
x_4[1,type=float]
y_4[1,type=int]
x_5[3,type=float]
y_5[3,type=int]
c_5[3,type=int]
x_6[4,type=float]
y_6[4,type=int]
c_6[4,type=int]
x_7[1,type=float]
y_7[1,type=int]
x_8[2,type=float]
y_8[2,type=int]
c_8[2,type=int]
x_9[1,type=float]
y_9[1,type=int]
x_10[2,type=float]
y_10[2,type=int]
c_10[2,type=int]
x_11[1,type=float]
y_11[1,type=int]
x_12[2,type=float]
y_12[2,type=int]
c_12[2,type=int]
x_13[1,type=float]
y_13[1,type=int]
x_14[8,type=float]
y_14[8,type=int]
c_14[8,type=int]
x_15[2,type=float]
y_15[2,type=int]
c_15[2,type=int]
x_16[5,type=float]
y_16[5,type=int]
c_16[5,type=int]
x_17[3,type=float]
y_17[3,type=int]
c_17[3,type=int]
x_18[1,type=float]
y_18[1,type=int]
x_19[1,type=float]
y_19[1,type=int]
x_20[4,type=float]
y_20[4,type=int]
c_20[4,type=int]
x_21[2,type=float]
y_21[2,type=int]
c_21[2,type=int]
x_22[1,type=float]
y_22[1,type=int]
x_23[1,type=float]
y_23[1,type=int]
x_24[1,type=float]
y_24[1,type=int]
x_25[2,type=float]
y_25[2,type=int]
c_25[2,type=int]
x_26[1,type=float]
y_26[1,type=int]
x_27[2,type=float]
y_27[2,type=int]
c_27[2,type=int]
x_28[1,type=float]
y_28[1,type=int]
x_29[1,type=float]
y_29[1,type=int]

## Connections
rho>z:regime_prior
z>x_0:regime_condition
x_0>y_0:source_likelihood
z>x_1:regime_condition
x_1>y_1:source_likelihood
c_1>y_1:conditioned_context
z>x_2:regime_condition
x_2>y_2:source_likelihood
c_2>y_2:conditioned_context
z>x_3:regime_condition
x_3>y_3:source_likelihood
z>x_4:regime_condition
x_4>y_4:source_likelihood
z>x_5:regime_condition
x_5>y_5:source_likelihood
c_5>y_5:conditioned_context
z>x_6:regime_condition
x_6>y_6:source_likelihood
c_6>y_6:conditioned_context
z>x_7:regime_condition
x_7>y_7:source_likelihood
z>x_8:regime_condition
x_8>y_8:source_likelihood
c_8>y_8:conditioned_context
z>x_9:regime_condition
x_9>y_9:source_likelihood
z>x_10:regime_condition
x_10>y_10:source_likelihood
c_10>y_10:conditioned_context
z>x_11:regime_condition
x_11>y_11:source_likelihood
z>x_12:regime_condition
x_12>y_12:source_likelihood
c_12>y_12:conditioned_context
z>x_13:regime_condition
x_13>y_13:source_likelihood
z>x_14:regime_condition
x_14>y_14:source_likelihood
c_14>y_14:conditioned_context
z>x_15:regime_condition
x_15>y_15:source_likelihood
c_15>y_15:conditioned_context
z>x_16:regime_condition
x_16>y_16:source_likelihood
c_16>y_16:conditioned_context
z>x_17:regime_condition
x_17>y_17:source_likelihood
c_17>y_17:conditioned_context
z>x_18:regime_condition
x_18>y_18:source_likelihood
z>x_19:regime_condition
x_19>y_19:source_likelihood
z>x_20:regime_condition
x_20>y_20:source_likelihood
c_20>y_20:conditioned_context
z>x_21:regime_condition
x_21>y_21:source_likelihood
c_21>y_21:conditioned_context
z>x_22:regime_condition
x_22>y_22:source_likelihood
z>x_23:regime_condition
x_23>y_23:source_likelihood
z>x_24:regime_condition
x_24>y_24:source_likelihood
z>x_25:regime_condition
x_25>y_25:source_likelihood
c_25>y_25:conditioned_context
z>x_26:regime_condition
x_26>y_26:source_likelihood
z>x_27:regime_condition
x_27>y_27:source_likelihood
c_27>y_27:conditioned_context
z>x_28:regime_condition
x_28>y_28:source_likelihood
z>x_29:regime_condition
x_29>y_29:source_likelihood

## InitialParameterization
rho={(1.0)}

## Equations
p(z, local_latents, observations) = p(z) * product_i p_i(local_latents_i, observations_i | z)

## Time
Static
DiscreteTime

## ActInfOntologyAnnotation
rho=PriorBelief
z=HiddenState
x_0=Parameter
y_0=Observation
x_1=Parameter
y_1=Observation
c_1=Observation
x_2=Parameter
y_2=Observation
c_2=Observation
x_3=Parameter
y_3=Observation
x_4=Parameter
y_4=Observation
x_5=Parameter
y_5=Observation
c_5=Observation
x_6=Parameter
y_6=Observation
c_6=Observation
x_7=Parameter
y_7=Observation
x_8=Parameter
y_8=Observation
c_8=Observation
x_9=Parameter
y_9=Observation
x_10=Parameter
y_10=Observation
c_10=Observation
x_11=Parameter
y_11=Observation
x_12=Parameter
y_12=Observation
c_12=Observation
x_13=Parameter
y_13=Observation
x_14=Parameter
y_14=Observation
c_14=Observation
x_15=Parameter
y_15=Observation
c_15=Observation
x_16=Parameter
y_16=Observation
c_16=Observation
x_17=Parameter
y_17=Observation
c_17=Observation
x_18=Parameter
y_18=Observation
x_19=Parameter
y_19=Observation
x_20=Parameter
y_20=Observation
c_20=Observation
x_21=Parameter
y_21=Observation
c_21=Observation
x_22=Parameter
y_22=Observation
x_23=Parameter
y_23=Observation
x_24=Parameter
y_24=Observation
x_25=Parameter
y_25=Observation
c_25=Observation
x_26=Parameter
y_26=Observation
x_27=Parameter
y_27=Observation
c_27=Observation
x_28=Parameter
y_28=Observation
x_29=Parameter
y_29=Observation

## JointContract
{
  "schema_version": "active-computeference.gnn-joint-contract.v1",
  "composition_id": "selected-stack-two-slice",
  "scope": "Authored full selected-query product law at two per-population observation indices. Mathematical binary inputs only; no native observations, global physical clock, causal identification or qualification.",
  "assumptions": [
    "The 60 static rates have their actual selected Beta(1,1) priors. Cross-profile and context-factor independence is an explicit authored assumption.",
    "Each declared population supplies one binary value at each of two abstract observation slices; context assignment is supplied, not generated.",
    "The same rate parameter is shared across both slices. An equivalent duplicated state has Dirac persistence and 60 intrinsic continuous dimensions, not 120 independent rates.",
    "One degenerate regime with probability 1 is only an engine wrapper; no uncertain cross-profile shared regime is inferred.",
    "Units on the binary mathematical inputs are authored annotations when the source declares none; native event meanings and unknown native units remain unchanged."
  ],
  "regime_ids": [
    "selected"
  ],
  "components": [
    {
      "component_id": "H01",
      "profile_id": "H01",
      "observable_id": "trap_frequency",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/H01_trap_frequency.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "H02",
      "profile_id": "H02",
      "observable_id": "isa_mismatch",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/H02_isa_mismatch.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        }
      ]
    },
    {
      "component_id": "H03",
      "profile_id": "H03",
      "observable_id": "retirement_stall",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/H03_retirement_stall.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        }
      ]
    },
    {
      "component_id": "H04",
      "profile_id": "H04",
      "observable_id": "weak_allowed_outcome",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/H04_weak_allowed_outcome.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "H05",
      "profile_id": "H05",
      "observable_id": "boot_handoff_failure",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/H05_boot_handoff_failure.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "H06",
      "profile_id": "H06",
      "observable_id": "descriptor_error",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/H06_descriptor_error.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 2,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        },
        {
          "context": 2,
          "value": 1
        }
      ]
    },
    {
      "component_id": "H07",
      "profile_id": "H07",
      "observable_id": "dma_permission_fault",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/H07_dma_permission_fault.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 2,
          "value": 0
        },
        {
          "context": 3,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        },
        {
          "context": 2,
          "value": 1
        },
        {
          "context": 3,
          "value": 1
        }
      ]
    },
    {
      "component_id": "H08",
      "profile_id": "H08",
      "observable_id": "replay_mismatch",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/H08_replay_mismatch.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "H09",
      "profile_id": "H09",
      "observable_id": "syscall_errno",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/H09_syscall_errno.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        }
      ]
    },
    {
      "component_id": "H10",
      "profile_id": "H10",
      "observable_id": "deadline_exceedance",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/H10_deadline_exceedance.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "H11",
      "profile_id": "H11",
      "observable_id": "page_fault",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/H11_page_fault.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        }
      ]
    },
    {
      "component_id": "H12",
      "profile_id": "H12",
      "observable_id": "lost_acknowledged_write",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/H12_lost_acknowledged_write.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "H13",
      "profile_id": "H13",
      "observable_id": "command_error",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/H13_command_error.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        }
      ]
    },
    {
      "component_id": "H14",
      "profile_id": "H14",
      "observable_id": "policy_false_accept",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/H14_policy_false_accept.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "S01",
      "profile_id": "S01",
      "observable_id": "compiler_divergence",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/S01_compiler_divergence.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 2,
          "value": 0
        },
        {
          "context": 3,
          "value": 0
        },
        {
          "context": 4,
          "value": 0
        },
        {
          "context": 5,
          "value": 0
        },
        {
          "context": 6,
          "value": 0
        },
        {
          "context": 7,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        },
        {
          "context": 2,
          "value": 1
        },
        {
          "context": 3,
          "value": 1
        },
        {
          "context": 4,
          "value": 1
        },
        {
          "context": 5,
          "value": 1
        },
        {
          "context": 6,
          "value": 1
        },
        {
          "context": 7,
          "value": 1
        }
      ]
    },
    {
      "component_id": "S02",
      "profile_id": "S02",
      "observable_id": "gc_deadline_exceedance",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/S02_gc_deadline_exceedance.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        }
      ]
    },
    {
      "component_id": "S03",
      "profile_id": "S03",
      "observable_id": "wasm_trap",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/S03_wasm_trap.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 2,
          "value": 0
        },
        {
          "context": 3,
          "value": 0
        },
        {
          "context": 4,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        },
        {
          "context": 2,
          "value": 1
        },
        {
          "context": 3,
          "value": 1
        },
        {
          "context": 4,
          "value": 1
        }
      ]
    },
    {
      "component_id": "S04",
      "profile_id": "S04",
      "observable_id": "frame_loss",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/S04_frame_loss.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 2,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        },
        {
          "context": 2,
          "value": 1
        }
      ]
    },
    {
      "component_id": "S05",
      "profile_id": "S05",
      "observable_id": "route_unreachability",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/S05_route_unreachability.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "S06",
      "profile_id": "S06",
      "observable_id": "retransmission",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/S06_retransmission.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "S07",
      "profile_id": "S07",
      "observable_id": "quic_stream_failure",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/S07_quic_stream_failure.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 2,
          "value": 0
        },
        {
          "context": 3,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        },
        {
          "context": 2,
          "value": 1
        },
        {
          "context": 3,
          "value": 1
        }
      ]
    },
    {
      "component_id": "S08",
      "profile_id": "S08",
      "observable_id": "dns_cache_hit",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/S08_dns_cache_hit.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        }
      ]
    },
    {
      "component_id": "S09",
      "profile_id": "S09",
      "observable_id": "invalid_credential_accept",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/S09_invalid_credential_accept.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "S10",
      "profile_id": "S10",
      "observable_id": "api_error",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/S10_api_error.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "S11",
      "profile_id": "S11",
      "observable_id": "transaction_abort",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/S11_transaction_abort.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "S12",
      "profile_id": "S12",
      "observable_id": "cache_hit",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/S12_cache_hit.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        }
      ]
    },
    {
      "component_id": "S13",
      "profile_id": "S13",
      "observable_id": "leader_failover_failure",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/S13_leader_failover_failure.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "S14",
      "profile_id": "S14",
      "observable_id": "known_span_missing",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/S14_known_span_missing.gnn.md"
      },
      "observations": [
        {
          "context": 0,
          "value": 0
        },
        {
          "context": 1,
          "value": 0
        },
        {
          "context": 0,
          "value": 1
        },
        {
          "context": 1,
          "value": 1
        }
      ]
    },
    {
      "component_id": "S15",
      "profile_id": "S15",
      "observable_id": "vm_exit_failure",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/S15_vm_exit_failure.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    },
    {
      "component_id": "S16",
      "profile_id": "S16",
      "observable_id": "reconciliation_failure",
      "units": "authored binary indicator",
      "model_refs": {
        "selected": "models/queries/contextual/S16_reconciliation_failure.gnn.md"
      },
      "observations": [
        0,
        1
      ]
    }
  ],
  "source_bindings": {
    "models/queries/H01_trap_frequency.gnn.md": {
      "sha256": "2f089226a546f0f7efb076978e4d3a419546ab21cfbb137af82b8597af22b483",
      "bytes": 2915
    },
    "models/queries/H01_trap_frequency.stack.yaml": {
      "sha256": "31b89a0ba7f5307c84290061f7669d5e78d22241b7bc12fda8ea2bf13d4c5be2",
      "bytes": 2724
    },
    "models/queries/H04_weak_allowed_outcome.gnn.md": {
      "sha256": "4d75a0175efe61fd87ccae248f44777d40dfdc42b337c6c3642b50541dd974fc",
      "bytes": 2979
    },
    "models/queries/H04_weak_allowed_outcome.stack.yaml": {
      "sha256": "6d90691b653c88074027771fc9d9be1efd667e2d8193860c47194335ed76ac87",
      "bytes": 2868
    },
    "models/queries/H08_replay_mismatch.gnn.md": {
      "sha256": "8c814cc5cb005905fa58e36042121a7e7e3dda6a0f1bbdd6156892a824d7eea2",
      "bytes": 2888
    },
    "models/queries/H08_replay_mismatch.stack.yaml": {
      "sha256": "89e5c502dfd9d5cfe768ebaf19bc43519ff34a7c09e398cb4101b3ffb9585589",
      "bytes": 2690
    },
    "models/queries/S05_route_unreachability.gnn.md": {
      "sha256": "021bd3ed81db7329d00d3f74e8dba8da4df54c27049596639f26b1b76780566f",
      "bytes": 2948
    },
    "models/queries/S05_route_unreachability.stack.yaml": {
      "sha256": "ff1861abd60a6ff1355e66a4389542c56d2c3fbd90888839adb4adbba58ff93b",
      "bytes": 2834
    },
    "models/queries/S09_invalid_credential_accept.gnn.md": {
      "sha256": "db7e924e83858b4a7852fa218794009b57e176ceb9ba11dfbecefd8ef51f3647",
      "bytes": 3020
    },
    "models/queries/S09_invalid_credential_accept.stack.yaml": {
      "sha256": "530350eed2856a3d0b7b057f12693ca8687387328f4e46be6c1511d91e68f7bd",
      "bytes": 2946
    },
    "models/queries/S10_api_error.gnn.md": {
      "sha256": "57ab00437b4f5ebc5607d14cc4cfb852e2ef74cba5508eda507f6a069f705ad1",
      "bytes": 2925
    },
    "models/queries/S10_api_error.stack.yaml": {
      "sha256": "689424a1d68a219bda9279bb4ee96fed6e262e9dd0e02a7970c8f8369bf90c61",
      "bytes": 3028
    },
    "models/queries/contextual/H02_isa_mismatch.gnn.md": {
      "sha256": "a4b6c6745369c305711c659c502b70506417c72b09415e8b1db3c04d6669bfb0",
      "bytes": 2576
    },
    "models/queries/contextual/H02_isa_mismatch.stack.yaml": {
      "sha256": "901824fd3c8864a8b53e78ede75034f0000d07ad2830a04b8a22a474a7195e56",
      "bytes": 4123
    },
    "models/queries/contextual/H03_retirement_stall.gnn.md": {
      "sha256": "4a573ace42c0b11af6a69fb3bfbff0bbe3bf583ac266a07ad9917247d4e4a014",
      "bytes": 2512
    },
    "models/queries/contextual/H03_retirement_stall.stack.yaml": {
      "sha256": "ccbf1155b9ade0b1fbc4c460cae7dd1d7e867892063fcaab6d57ca47cc921f39",
      "bytes": 3970
    },
    "models/queries/contextual/H05_boot_handoff_failure.gnn.md": {
      "sha256": "2c6f4b40863dbb6fff8f8aa2985ae5f24cb75641614364a588471342abd8222f",
      "bytes": 2828
    },
    "models/queries/contextual/H05_boot_handoff_failure.stack.yaml": {
      "sha256": "90baa21b7175cf56ad1ecf2fea17fb3fc4a2386ca9310ffec3f56d9afc627cbd",
      "bytes": 4770
    },
    "models/queries/contextual/H06_descriptor_error.gnn.md": {
      "sha256": "8709421dd63c973ad583f04f6152fd1947273807b7148e17e726a3b95ca2d7b2",
      "bytes": 3115
    },
    "models/queries/contextual/H06_descriptor_error.stack.yaml": {
      "sha256": "dfd06e9cd49ca76a1bf7a2b83d505cd39ef742ed4b822a24ef7d401a4cd0fed5",
      "bytes": 5734
    },
    "models/queries/contextual/H07_dma_permission_fault.gnn.md": {
      "sha256": "318c21370b8f694eae4ed57b658fe180ff247da2cb0d2ba2fd237293379fb909",
      "bytes": 2723
    },
    "models/queries/contextual/H07_dma_permission_fault.stack.yaml": {
      "sha256": "2071b899a8cb55edd5ca3d24f24d3b61d16553ce247a56a27b66c2c0ce96ed4a",
      "bytes": 4544
    },
    "models/queries/contextual/H09_syscall_errno.gnn.md": {
      "sha256": "ebf8f3abbf2d3f0a8f143ff42f5a92ff34897a5cd5ac358851772e2b5f5894eb",
      "bytes": 3302
    },
    "models/queries/contextual/H09_syscall_errno.stack.yaml": {
      "sha256": "f74711d8b8c6d0be4af4a86a525cdf0770d34571a7bc70497ccfdd52351fdddc",
      "bytes": 3149
    },
    "models/queries/contextual/H10_deadline_exceedance.gnn.md": {
      "sha256": "a3dd9bb75cbae0846cf69fd397eb47c067c84909b523b41f764627173d8b8da4",
      "bytes": 3360
    },
    "models/queries/contextual/H10_deadline_exceedance.stack.yaml": {
      "sha256": "314c7f13b456f1838a93b74535e046eaad6ad4ae82874e8613e9d6f39968c442",
      "bytes": 3216
    },
    "models/queries/contextual/H11_page_fault.gnn.md": {
      "sha256": "5cfec208636008a3d4ba7dc00007166413261112c092570756f088b7d251ef76",
      "bytes": 3395
    },
    "models/queries/contextual/H11_page_fault.stack.yaml": {
      "sha256": "9fcf7f2a9689d17d4b3ab41374a021ad85216e035e2d43a8fef4429ab510b5a7",
      "bytes": 3219
    },
    "models/queries/contextual/H12_lost_acknowledged_write.gnn.md": {
      "sha256": "b61c2eccef6a5a26027e1afbf9f99c94e8b59a764e10c76357172c54ee4520e2",
      "bytes": 3478
    },
    "models/queries/contextual/H12_lost_acknowledged_write.stack.yaml": {
      "sha256": "7cee12037fcfb6be8c983bcc54b3914a4a5ffe596dd5389edcee165223769100",
      "bytes": 3358
    },
    "models/queries/contextual/H13_command_error.gnn.md": {
      "sha256": "b288b5ba2cf90a7d52f97a8cdeb2d52e63f9ebbb717d7294ab2fc8de3ed514c3",
      "bytes": 3307
    },
    "models/queries/contextual/H13_command_error.stack.yaml": {
      "sha256": "c65f87301c2f02a842f1e5be7ae187d9d767a1a4fe63023020a65ac898a575ba",
      "bytes": 3132
    },
    "models/queries/contextual/H14_policy_false_accept.gnn.md": {
      "sha256": "57bd87c62f5fafdc1d1216fffb9e4463a3762268e790307ebaf29f7d6e7eff62",
      "bytes": 3287
    },
    "models/queries/contextual/H14_policy_false_accept.stack.yaml": {
      "sha256": "b3c254cf000f028ec3db0ce55878ec1997b5bd5f02265b26e279ee78dfed2582",
      "bytes": 3118
    },
    "models/queries/contextual/S01_compiler_divergence.gnn.md": {
      "sha256": "ed8dc2e280d3a2dd7bc97db43fee367b3fefce8a10b926a6513523be11f03fea",
      "bytes": 3740
    },
    "models/queries/contextual/S01_compiler_divergence.stack.yaml": {
      "sha256": "52b3ddcb7ff4c22cbbf1c65903972d96cf8d535b00112f492b9e9c23f06212c2",
      "bytes": 3487
    },
    "models/queries/contextual/S02_gc_deadline_exceedance.gnn.md": {
      "sha256": "7f353d6e9e82a053efe86d16852d05e21a2ba646ef79db644f2f81338c8d5b52",
      "bytes": 3343
    },
    "models/queries/contextual/S02_gc_deadline_exceedance.stack.yaml": {
      "sha256": "b9c3e7843360777251bd167f1e5607d6e12105b1ae2b87d45bf89720650c9661",
      "bytes": 3151
    },
    "models/queries/contextual/S03_wasm_trap.gnn.md": {
      "sha256": "dea106d4a65153ef558a982b00707abe2f32e22f759ceb1467277eca110cd236",
      "bytes": 3363
    },
    "models/queries/contextual/S03_wasm_trap.stack.yaml": {
      "sha256": "4dbd697ecab8bb551ae02a8becc85ec9d17dba52025b7bdd91e5577bb885221c",
      "bytes": 3106
    },
    "models/queries/contextual/S04_frame_loss.gnn.md": {
      "sha256": "007bbc8de3c47e205339fa4669b9b2691dcdffb145fa13d6e78ae76d18ec66a5",
      "bytes": 2944
    },
    "models/queries/contextual/S04_frame_loss.stack.yaml": {
      "sha256": "b4143a984831fa99bbfbdde549dcb81a837463ddc317c9d6cbba2a96dc76e5b0",
      "bytes": 5179
    },
    "models/queries/contextual/S06_retransmission.gnn.md": {
      "sha256": "a6ac6821a5047bc6772b6179a52237e99dfee913e431de6857fec0e6b3233a7d",
      "bytes": 2857
    },
    "models/queries/contextual/S06_retransmission.stack.yaml": {
      "sha256": "07e348ec13b11213ca78634bcbb9808f0f784774961ae4461b0f2303717f946a",
      "bytes": 5082
    },
    "models/queries/contextual/S07_quic_stream_failure.gnn.md": {
      "sha256": "3a74dc05912af1d58ff392e283658034865e44e0b20a53e8a5a4595f22894b8a",
      "bytes": 3171
    },
    "models/queries/contextual/S07_quic_stream_failure.stack.yaml": {
      "sha256": "02a4c92f376d7fad9dc37127074d1d9a3eb30602faae68a2f620d66c665e6243",
      "bytes": 5664
    },
    "models/queries/contextual/S08_dns_cache_hit.gnn.md": {
      "sha256": "0456de650f5cff1e24135e210870c8a0c53ed7b5c631e11358f344b81effb2b9",
      "bytes": 2919
    },
    "models/queries/contextual/S08_dns_cache_hit.stack.yaml": {
      "sha256": "0fb4111428dcd3a1b222d76ae7b8414754611e06e210b0f21da160f8f93c61a7",
      "bytes": 5178
    },
    "models/queries/contextual/S11_transaction_abort.gnn.md": {
      "sha256": "06a6b75a02b8eb36d1f953905768f957611aa72dabca340d016a137d8be71604",
      "bytes": 2886
    },
    "models/queries/contextual/S11_transaction_abort.stack.yaml": {
      "sha256": "43728d98bbffd31a1a9078e68914d7b274d9c3de5593125202313e96d873e813",
      "bytes": 5132
    },
    "models/queries/contextual/S12_cache_hit.gnn.md": {
      "sha256": "1a5b55efc1174106443b6ba1beaeaf3ae80dcfaedaba0b65fd2be1b53c6a9e7b",
      "bytes": 3075
    },
    "models/queries/contextual/S12_cache_hit.stack.yaml": {
      "sha256": "f8fc15677cd5685666616a7079e6581434f2b12bc35095f9ae8bd2792f93a9a4",
      "bytes": 5602
    },
    "models/queries/contextual/S13_leader_failover_failure.gnn.md": {
      "sha256": "3d16cc7e2103ff09188471298656287775d41f727f6d860115c9800f9b964920",
      "bytes": 3202
    },
    "models/queries/contextual/S13_leader_failover_failure.stack.yaml": {
      "sha256": "7e5153fb93115edb906ee90f5b1cbc6e9e1a172687c2ba920e6fee38eed97ed6",
      "bytes": 5870
    },
    "models/queries/contextual/S14_known_span_missing.gnn.md": {
      "sha256": "4848b0b13deaeff6b652702ab2052dad6e97faec2250c2271d476e6639434ea2",
      "bytes": 2942
    },
    "models/queries/contextual/S14_known_span_missing.stack.yaml": {
      "sha256": "c9d42537313f6c7c0f5c51813a32ffec09e733edace015f1fa919fe177e78272",
      "bytes": 5256
    },
    "models/queries/contextual/S15_vm_exit_failure.gnn.md": {
      "sha256": "8ee89da854399958bc038aa6bcb9365ef1d991d535876bf247a3f125e39770e7",
      "bytes": 2566
    },
    "models/queries/contextual/S15_vm_exit_failure.stack.yaml": {
      "sha256": "0b0750ce44d0fb58ca073f46a545ff1e0d6a8280d90da6e31d6a825a5884e395",
      "bytes": 4274
    },
    "models/queries/contextual/S16_reconciliation_failure.gnn.md": {
      "sha256": "ef868557ad7b64feec5105992bfd8d09780c111085032bccfe46f1c043fda01c",
      "bytes": 3282
    },
    "models/queries/contextual/S16_reconciliation_failure.stack.yaml": {
      "sha256": "cbf7c60f370dee7d653588b52ec8d63c3cbe4ea6532ac95158def86ce7f965b1",
      "bytes": 6165
    }
  }
}

## Footer
Explicit joint-frontend contract v1. Component observation blocks are conditionally independent only under the stated authored assumptions; no native calibration, causal identification or qualification follows.
