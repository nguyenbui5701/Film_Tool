"""Run isolated film CLI stages, stopping at human review boundaries."""
import argparse
import math
import os
from pathlib import Path
import subprocess
import sys

import filmdub as f


STAGES = ('prepare', 'asr', 'ocr', 'hybrid', 'screen-text', 'export', 'import', 'audio', 'render', 'package', 'capcut')


class Workflow:
    def __init__(self, config, args):
        self.c, self.args = config, args
        self.source_job = f.safe_id(config['source_job'])
        self.job = f.safe_id(config['ocr_job'])
        if self.source_job == self.job:
            raise ValueError('source_job and ocr_job must be different.')
        self.root = f.inside(f.JOBS, self.job)
        self.video = self.path(config['video'])
        self.render_name = f.safe_id(config['render_name'])
        self.request = f.inside(self.root, config['request_file'])
        self.translations = f.inside(self.root, config['translations_file'])
        self.package_path = f.inside(self.root, config['package_file'])
        outputs = (self.request, self.translations, self.package_path)
        if (len(set(outputs)) != 3 or any(p.parent != self.root or p.suffix != '.json'
                or p.name in ('dialogue.json', 'ocr-review.json', 'source_probe.json', 'asr.reference.json')
                for p in outputs)):
            raise ValueError('Use three distinct, non-reserved JSON filenames directly inside the OCR job.')
        if type(config.get('asr_reference', False)) is not bool:
            raise ValueError('asr_reference must be true or false.')
        if config.get('asr_language', 'auto') not in ('auto', 'zh', 'ko'):
            raise ValueError('Invalid asr_language.')
        roi = config['chinese_roi']
        if roi != 'auto' and (not isinstance(roi, list) or len(roi) != 4
                or any(type(v) is not int or v < 0 or v % 2 for v in roi) or min(roi[2:]) <= 0):
            raise ValueError('chinese_roi needs even x/y/width/height; dimensions must be positive.')
        if type(config.get('lane_samples', 48)) is not int or not 8 <= config.get('lane_samples', 48) <= 200:
            raise ValueError('lane_samples must be an integer from 8 to 200.')
        if not math.isfinite(config['probe_seconds']) or config['probe_seconds'] <= 0:
            raise ValueError('probe_seconds must be positive.')
        f.validate_max_tempo(config['max_tempo'])
        if not math.isfinite(config['background_gain_db']) or not -40 <= config['background_gain_db'] <= 6:
            raise ValueError('background_gain_db must be between -40 and 6.')
        if config.get('subtitle_placement', 'template') not in ('template', 'ocr'):
            raise ValueError('subtitle_placement must be template or ocr.')
        if not isinstance(config.get('subtitle_look_project', ''), str):
            raise ValueError('subtitle_look_project must be a project directory or an empty string.')
        if type(config.get('keep_crop_video', False)) is not bool:
            raise ValueError('keep_crop_video must be true or false.')
        if config.get('crop_storage', 'compact') not in ('compact', 'legacy'):
            raise ValueError('crop_storage must be compact or legacy.')
        if config.get('caption_layout', 'legacy') not in ('legacy', 'centered'):
            raise ValueError('caption_layout must be legacy or centered.')
        if config.get('subtitle_filter', 'off') not in ('off', 'white-outline'):
            raise ValueError('subtitle_filter must be off or white-outline.')
        if config.get('subtitle_language_filter', 'off') not in ('off', 'confirmed-lane'):
            raise ValueError('subtitle_language_filter must be off or confirmed-lane.')
        if config.get('asr_assist', 'off') not in ('off', 'review'):
            raise ValueError('asr_assist must be off or review.')
        if config.get('asr_assist') == 'review' and not config.get('asr_reference', False):
            raise ValueError('asr_assist=review requires asr_reference=true.')

    @staticmethod
    def path(value):
        path = Path(os.path.expandvars(value)).expanduser()
        return (path if path.is_absolute() else f.ROOT/path).resolve()

    def run(self, script, *arguments, capcut=False):
        python = (f.ROOT/'.venvs/capcut/Scripts/python.exe') if capcut else Path(sys.executable)
        command = [str(python), '-B', '-X', 'utf8', str(f.ROOT/script), *map(str, arguments)]
        f.log(('DRY RUN: ' if self.args.dry_run else 'RUN: ') + subprocess.list2cmdline(command))
        if not self.args.dry_run:
            if not python.is_file():
                raise ValueError('Missing Python environment: ' + str(python))
            subprocess.run(command, cwd=f.ROOT, check=True)

    def load(self, job):
        root, data = f.load_job(job)
        if Path(data['source']['path']).resolve() != self.video:
            raise ValueError(f'{job} belongs to a different video. Use new job names.')
        return root, data

    def require_review(self, name):
        if not getattr(self.args, name) and not self.args.dry_run:
            raise ValueError('Review first, then supply --' + name.replace('_', '-') + '.')

    def roi(self):
        if self.c['chinese_roi'] != 'auto':
            return self.c['chinese_roi']
        if self.args.dry_run:
            return ['<x>', '<y>', '<width>', '<height>']
        from film_subtitle_lanes import selected_roi
        root, data = self.load(self.source_job)
        if self.c.get('subtitle_language_filter') == 'confirmed-lane':
            from film_confirmed_lane import context, safe_roi
            evidence = context(self.path(self.c['subtitle_lane_confirmation']), data['source'])
            if self.c.get('subtitle_lane') != evidence['lane']['id']:
                raise ValueError('Selected lane changed; confirm the Chinese lane again.')
            return safe_roi(f.read_json(root/'subtitle-lanes.json'), evidence['lane']['id'])
        return selected_roi(f.read_json(root/'subtitle-lanes.json'), data['source'],
                            self.c.get('subtitle_lane'))

    def crop_options(self):
        if self.c.get('subtitle_language_filter') == 'confirmed-lane':
            if not self.c.get('subtitle_lane_confirmation'):
                raise ValueError('Confirm the Chinese subtitle lane in the UI before running OCR/import.')
            if not self.args.dry_run:
                from film_confirmed_lane import context
                _, data = self.load(self.source_job)
                evidence = context(self.path(self.c['subtitle_lane_confirmation']), data['source'])
                if self.c.get('subtitle_lane') != evidence['lane']['id']:
                    raise ValueError('Selected lane changed; confirm the Chinese subtitle lane again.')
        return ['--crop-storage', self.c.get('crop_storage', 'compact'),
                '--caption-layout', self.c.get('caption_layout', 'legacy'),
                '--subtitle-filter', self.c.get('subtitle_filter', 'off')] + (
            ['--keep-crop-video'] if self.c.get('keep_crop_video', False) else []) + [
                '--asr-assist', self.c.get('asr_assist', 'off'),
                '--subtitle-language-filter', self.c.get('subtitle_language_filter', 'off')] + (
            ['--subtitle-lane-confirmation', str(self.path(self.c['subtitle_lane_confirmation']))]
            if self.c.get('subtitle_language_filter') == 'confirmed-lane' and self.c.get('subtitle_lane_confirmation') else [])

    def ensure_package(self):
        if not self.args.dry_run:
            from film_ai_review_gate import require_final
            root, data = self.load(self.job)
            require_final(data, root)
        if self.package_path.exists() and not self.args.dry_run:
            from prepare_capcut_film import package
            root, data = self.load(self.job)
            expected = package(root, data, self.render_name, None)
            if f.read_json(self.package_path) != expected:
                raise ValueError('Existing package is stale. Use a new package_file; nothing overwritten.')
            f.log('Reusing verified package: ' + str(self.package_path))
        else:
            self.run('prepare_capcut_film.py', '--job', self.job, '--render', self.render_name,
                     '--output', self.package_path)

    def execute(self, stage):
        if stage == 'asr':
            if self.args.dry_run:
                self.run('filmdub.py', 'transcribe', '--job', self.source_job,
                         '--language', self.c.get('asr_language', 'auto'))
                return
            _, data = self.load(self.source_job)
            if data['lines'] or data.get('asr_provenance', {}).get('complete'):
                f.log('Reusing existing ASR source job; no transcript overwritten.')
            else:
                self.run('filmdub.py', 'transcribe', '--job', self.source_job,
                         '--language', self.c.get('asr_language', 'auto'))
            return
        if stage == 'prepare':
            parent = f.inside(f.JOBS, self.source_job)
            data = None
            if (parent/'dialogue.json').exists():
                _, data = self.load(self.source_job)
                f.log('Reusing source job; source file verified.')
            else:
                self.run('filmdub.py', 'init', '--job', self.source_job, self.video)
            if self.c.get('asr_reference', False) and not (data and
                    (data['lines'] or data.get('asr_provenance', {}).get('complete'))):
                self.run('filmdub.py', 'transcribe', '--job', self.source_job,
                         '--language', self.c.get('asr_language', 'auto'))
            if self.c['chinese_roi'] == 'auto':
                self.run('film_subtitle_lanes.py', 'discover', '--job', self.source_job,
                         '--samples', self.c.get('lane_samples', 48))
            else:
                self.run('film_ocr.py', 'probe', '--job', self.source_job,
                         '--roi', *self.c['chinese_roi'], '--seconds', self.c['probe_seconds'],
                         *self.crop_options())
            f.log('STOP: inspect the crop and candidates before full OCR. ROI is specific to this video.')
            return
        if stage == 'ocr':
            self.require_review('roi_reviewed')
            if not self.args.dry_run:
                self.load(self.source_job)
            self.run('film_ocr.py', 'run', '--job', self.source_job, '--new-job', self.job,
                     '--roi', *self.roi(), *self.crop_options())
            f.log('STOP: review dialogue.json and ocr-review.json; exclude labels with dub=false.')
            return
        if stage == 'screen-text':
            self.require_review('roi_reviewed')
            if not self.args.dry_run:
                self.load(self.source_job)
            self.run('film_screen_text.py', '--job', self.source_job, '--roi', *self.roi())
            f.log('Screen text candidates are separate from dialogue/TTS; review before translating.')
            return
        ai_draft = False
        if not self.args.dry_run:
            _, data = self.load(self.job)
            ai_draft = bool(data.get('ai_review'))
        if stage == 'hybrid':
            self.run('film_hybrid_review.py', 'analyze', '--job', self.job, '--asr-job', self.source_job)
            f.log('STOP: review hybrid-review.html; no dialogue edits were applied.')
        elif stage == 'export':
            if not ai_draft:
                self.require_review('captions_reviewed')
            self.run('film_translation.py', 'export', '--job', self.job, '--output', self.request)
            f.log('STOP: send request + Prompt_film_translation_v1.txt to ChatGPT; save response to '
                  + str(self.translations))
        elif stage == 'import':
            self.run('film_translation.py', 'import', '--job', self.job, '--translations', self.translations)
            f.log('AI draft: generate listening samples next; final review is required before render.' if ai_draft
                  else 'STOP: review Vietnamese wording and flagged source interpretations before audio.')
        elif stage == 'audio':
            if not ai_draft:
                self.require_review('wording_reviewed')
                self.run('filmdub.py', 'approve-audition', '--job', self.job)
            self.run('filmdub.py', 'generate', '--job', self.job, '--for-review',
                     '--max-tempo', self.c['max_tempo'])
            self.run('filmdub.py', 'separate', '--job', self.job)
            f.log('STOP: listen to listen.cast.html and background. No listening/publication approval was added.')
        elif stage == 'render':
            if self.args.background_reviewed:
                self.run('filmdub.py', 'review-background', '--job', self.job,
                         '--no-source-speech', '--effects-ok')
            self.run('filmdub.py', 'render', '--job', self.job, '--name', self.render_name,
                     '--for-review', '--background-gain-db', self.c['background_gain_db'],
                     '--timing-window', 'following-gap', '--max-tempo', self.c['max_tempo'])
            self.ensure_package()
            f.log('STOP: listen to renders/' + self.render_name + '/preview.vi.mp4 before final use.')
        elif stage == 'package':
            self.ensure_package()
        elif stage == 'capcut':
            self.ensure_package()
            if self.args.dry_run:
                # The actual paths are read from the verified package after rendering.
                background, dialogue = '<background-from-package.wav>', '<dialogue-from-package.wav>'
            else:
                package = f.read_json(self.package_path)
                background = package['audio']['background']['path']
                dialogue = package['audio']['dialogue']['path']
            look_args = (['--subtitle-look-project', self.path(self.c['subtitle_look_project'])]
                         if self.c.get('subtitle_look_project') else [])
            self.run('build_film_capcut_project.py', self.package_path,
                     '--video', self.video, '--background', background, '--dialogue', dialogue,
                     '--template-project', self.path(self.c['template_project']),
                     '--project-root', self.path(self.c['project_root']),
                     '--project-name', self.c['project_name'], '--original-audio', 'keep',
                     '--layout-mode', 'template', '--subtitle-placement', self.c['subtitle_placement'],
                     *look_args, '--install', capcut=True)
            f.log('Original audio is ON. Mute source video manually in CapCut. Do not also import mix.vi.wav.')


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage', choices=STAGES)
    p.add_argument('--config', type=Path, default=f.ROOT/'film_workflow.json')
    p.add_argument('--dry-run', action='store_true', help='Print commands only; no approval or output is written.')
    for flag in ('roi-reviewed', 'captions-reviewed', 'wording-reviewed', 'background-reviewed'):
        p.add_argument('--'+flag, action='store_true', help='Explicitly confirm your review, not an automatic check.')
    return p


def main():
    p = parser()
    args = p.parse_args()
    try:
        Workflow(f.read_json(args.config), args).execute(args.stage)
        return 0
    except KeyboardInterrupt:
        f.log('Interrupted; completed outputs and takes are retained.')
        return 130
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        f.log('Workflow stopped: ' + str(exc))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
