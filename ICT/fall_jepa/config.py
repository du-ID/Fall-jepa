from copy import deepcopy
from types import SimpleNamespace


PACKAGE_NAME = 'Fall-JEPA-designed for ICT-v1.0-powered by V4.1'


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
            'feature_dim': 384, 'motion_dim': 6,
            'hidden_dim': 384, 'num_proposals': 8, 'dropout': .1,
            'input_size': 224, 'history_frames': 8, 'future_frames': 8,
            'patch_size': 32, 'encoder_depth': 6, 'encoder_heads': 6,
            'encoder_causal': False, 'predictor_dim': 192, 'predictor_depth': 3,
            'predictor_heads': 6, 'tcn_channels': 384,
            'tcn_dilations': [1, 2, 4, 8], 'tcn_kernel_size': 3,
            'future_risk_weight': .9, 'trajectory_aggregation': 'expected',
            'trajectory_temperature': 1., 'trajectory_step_scale': .15,
            'use_cross_clip_temporal': True, 'cross_clip_layers': 1,
            'cross_clip_dropout': .1,
            'cross_clip_use_transition_features': True, 'cross_clip_use_real_time': True,
        },
        'data': {
            'data_root': '', 'metadata_csv': '', 'split_manifest': '',
            'seed': 42, 'split_seed': 42, 'input_size': 224,
            'history_frames': 8, 'future_frames': 8, 'sample_fps': 8.,
            'sampling_mode': 'time', 'sample_stride': 2, 'state_source': 'motion6',
            'min_motion_area': .001, 'cache_clips': True,
            'cache_namespace': 'supervised-v4', 'clip_cache_dir': '',
            'video_meta_cache': '', 'event_cache_path': '',
            'weak_event_labels': True, 'num_workers': 0,
            'video_train_num_workers': 0, 'video_eval_num_workers': 0,
            'temporal_min_unique_clips': 3, 'temporal_min_span_seconds': .75,
        },
        'pretrain': {
            'data_root': '', 'split_dir': '', 'official_split': 1,
            'output_dir': '', 'clips_per_video': 2,
            'epochs': 40, 'batch_size': 32, 'lr': .0003,
            'weight_decay': .04, 'weight_decay_final': .4,
            'ema_decay': .996, 'ema_final': 1., 'max_updates': 6000,
            'gradient_accumulation_steps': 2, 'warmup_updates': 300,
            'min_lr': .000001, 'amp': True, 'val_batches': 50,
            'validation_seed': 991, 'spatial_augmentation': True,
            'loss_masked': 1., 'loss_future': 1., 'loss_dynamics': .25,
            'loss_score': .3, 'mask_spatial_scales': [.15, .7],
            'mask_temporal_scale': 1., 'mask_blocks': [8, 2],
            'min_visible_tokens': 4, 'mask_sampling': 'legacy_prefix',
        },
        'train': {
            'epochs': 30, 'head_epochs': 10, 'batch_size': 32,
            'video_batch_size': 8, 'eval_video_batch_size': 4,
            'lr': .0001, 'weight_decay': .0001, 'amp': True,
            'grad_clip_norm': 5., 'gradient_accumulation_steps': 2,
            'encoder_lr_scale': .2, 'warmup_epochs': 2, 'min_lr': .000001,
            'checkpoint_stability_window': 3, 'checkpoint_min_epoch': 3,
            'checkpoint_min_accuracy': .55, 'checkpoint_max_positive_rate': .95,
            'checkpoint_min_unique_scores': 20,
            'trajectory_sigma': .1, 'trajectory_responsibility_temperature': .05,
            'loss_cls': 1., 'loss_traj': 1., 'loss_score': .3,
            'loss_smooth': .05, 'loss_current': .5, 'loss_future': .5,
            'loss_future_teacher': .25, 'loss_latent_distill': .1,
            'loss_logit_regularization': .001, 'logit_regularization_limit': 8.,
            'pos_weight': 1., 'video_pos_weight': 1., 'max_steps_per_epoch': 0,
        },
        'runtime': {'precision': 'bf16', 'cpu_threads': 8},
        'smoke': False, 'max_val_batches': 0,
    })
