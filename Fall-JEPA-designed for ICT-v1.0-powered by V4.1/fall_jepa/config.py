from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace


PACKAGE_NAME = 'Fall-JEPA-designed for ICT-v1.0-powered by V4.1'
STRATEGY = 'F42_COMBO_LAST_HEAD_R2'


class ConfigNode(SimpleNamespace):
    def to_dict(self):
        return {key: value.to_dict() if isinstance(value, ConfigNode) else deepcopy(value)
                for key, value in vars(self).items()}


def from_dict(mapping):
    return ConfigNode(**{key: from_dict(value) if isinstance(value, dict) else deepcopy(value)
                         for key, value in mapping.items()})


def default_config():
    return from_dict({
        'model': {
            'encoder_type': 'vjepa_vit', 'feature_dim': 384, 'motion_dim': 8,
            'hidden_dim': 384, 'num_proposals': 8, 'dropout': .1,
            'input_size': 224, 'history_frames': 8, 'future_frames': 8,
            'patch_size': 32, 'encoder_depth': 6, 'encoder_heads': 6,
            'encoder_causal': False, 'predictor_dim': 192, 'predictor_depth': 3,
            'predictor_heads': 6, 'temporal_type': 'tcn', 'tcn_channels': 384,
            'tcn_dilations': [1, 2, 4, 8], 'tcn_kernel_size': 3,
            'future_risk_weight': .9, 'trajectory_aggregation': 'expected',
            'trajectory_temperature': 1., 'trajectory_step_scale': .15,
            'state_source': 'motion8', 'velocity_clip': 4., 'human_gate': False,
            'use_cross_clip_temporal': True, 'cross_clip_layers': 1,
            'cross_clip_risk_residual': True, 'cross_clip_mil_fusion': False,
            'cross_clip_dropout': .1,
            'cross_clip_use_transition_features': True, 'cross_clip_use_real_time': True,
        },
        'data': {
            'data_root': '', 'metadata_csv': '', 'split_manifest': '',
            'seed': 42, 'split_seed': 42, 'input_size': 224,
            'history_frames': 8, 'future_frames': 8, 'sample_fps': 8.,
            'sampling_mode': 'time', 'sample_stride': 2, 'state_source': 'motion8',
            'velocity_clip': 4., 'human_enabled': True, 'human_backend': 'ssdlite',
            'human_weights': str(Path(__file__).resolve().parents[1] / 'weights' / 'person_ssdlite320.pth'),
            'human_weights_sha256': 'a79551df90c79834bcd3bb3845ef9d966b5449a3a9b2833ae8404778ca5d65d2',
            'human_device': 'cpu', 'human_detect_seconds': .25, 'human_hold_seconds': 1.,
            'human_score': .5, 'human_low_score': .2, 'human_match_iou': .2,
            'human_min_hits': 2, 'dense_train_bags': False,
            'adaptive_clip_sampling': True, 'use_dense_eval': True,
            'clips_per_video_train': 6, 'clips_per_video_eval': 16,
            'min_motion_area': .001, 'cache_clips': True,
            'cache_namespace': 'ict-f42-supervised-v1', 'clip_cache_dir': '',
            'video_meta_cache': '', 'event_cache_path': '',
            'weak_event_labels': True, 'num_workers': 0,
            'video_train_num_workers': 0, 'video_eval_num_workers': 0,
            'temporal_min_unique_clips': 3, 'temporal_min_span_seconds': .75,
        },
        'pretrain': {
            'dataset': 'ucf101', 'data_root': '', 'split_dir': '', 'official_split': 1,
            'output_dir': '', 'clips_per_video': 2,
            'batch_size': 32, 'lr': .0003,
            'weight_decay': .04, 'weight_decay_final': .4,
            'ema_decay': .996, 'ema_final': 1., 'max_updates': 6000,
            'gradient_accumulation_steps': 2, 'warmup_updates': 300,
            'min_lr': .000001, 'amp': True, 'val_batches': 50,
            'validation_seed': 991, 'spatial_augmentation': True,
            'loss_masked': 1., 'loss_future': 1., 'loss_dynamics': 0.,
            'mask_sampling': 'fixed_tube', 'mask_visible_fraction': .15,
            'anchor_start_updates': 1200, 'anchor_validation_batches': 8,
            'selection_metric': 'fixed_anchor_loss',
        },
        'train': {
            'experiment_profile': STRATEGY,
            'monitor_metric': 'video_top3_mean_MAP_90_95',
            'diagnostic_mode': '', 'use_video_bag': False,
            'epochs': 30, 'head_epochs': 10, 'batch_size': 32,
            'video_batch_size': 8, 'eval_video_batch_size': 4,
            'lr': .0001, 'weight_decay': .0001, 'amp': True,
            'grad_clip_norm': 5., 'gradient_accumulation_steps': 2,
            'encoder_lr_scale': .2, 'base_lr_scale': .1,
            'warmup_epochs': 2, 'min_lr': .000001,
            'checkpoint_stability_window': 3, 'checkpoint_min_epoch': 3,
            'checkpoint_min_accuracy': .55, 'checkpoint_max_positive_rate': .95,
            'checkpoint_min_unique_scores': 20,
            'trajectory_sigma': .1, 'trajectory_responsibility_temperature': .05,
            'loss_cls': 1., 'loss_traj': 1., 'loss_score': .3,
            'loss_smooth': .05, 'loss_current': .5, 'loss_future': .5,
            'loss_future_teacher': .25, 'loss_latent_distill': .1,
            'loss_logit_regularization': .001, 'logit_regularization_limit': 8.,
            'loss_video_temporal': 0.,
            'pos_weight': 1.,
        },
        'infer': {'human_gate_override': False, 'human_keep_visual_history': True},
        'runtime': {'precision': 'bf16', 'cpu_threads': 8},
    })
