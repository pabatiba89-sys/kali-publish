"""Exercise upload controls against real DOMs, including localized pages."""
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from playwright.async_api import TimeoutError as PlaywrightTimeoutError, async_playwright

from uploader.tk_uploader.main import TiktokVideo
from uploader.alipay_uploader.main import AlipayVideo
from uploader.web_publishers import InstagramWebVideo, XWebVideo, FacebookWebVideo, _wait_enabled
from uploader.youtube_uploader.main import YouTubeVideo
from uploader.xiaohongshu_uploader.main import XiaoHongShuVideo
from utils.browser_runtime import chromium_launch_options


class PublishFormTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.runtime = await async_playwright().start()
        self.browser = await self.runtime.chromium.launch(**chromium_launch_options(True))
        self.page = await self.browser.new_page()

    async def asyncTearDown(self):
        await self.browser.close()
        await self.runtime.stop()

    async def test_alipay_expands_settings_and_confirms_schedule(self):
        await self.page.set_content('''<button onclick="document.querySelector('#settings').hidden=false;this.hidden=true">展开</button>
            <section id="settings" hidden><label><input type="radio" name="mode" checked>立即发布</label>
              <label><input id="scheduled" type="radio" name="mode"
                onchange="document.querySelector('#date').hidden=false">定时发布 </label>
              <input id="date" hidden placeholder="请选择日期"
                onfocus="document.querySelector('#picker').hidden=false">
              <div id="picker" class="antd5-picker-dropdown" hidden>
                <button onclick="window.saved=document.querySelector('#date').value;this.parentElement.hidden=true">确 定</button></div>
              <button onclick="window.posts++">确认发布</button></section><script>window.posts=0</script>''')
        scheduled = (datetime.now(timezone(timedelta(hours=8))) + timedelta(days=1)).replace(second=0, microsecond=0)
        uploader = AlipayVideo('Title', 'unused', [], 'unused', publish_date=scheduled)
        await uploader.apply_schedule(self.page, timeout=1000)
        self.assertEqual(await self.page.evaluate('window.saved'), scheduled.strftime('%Y-%m-%d %H:%M'))
        self.assertTrue(await self.page.locator('#scheduled').is_checked())
        self.assertEqual(await self.page.evaluate('window.posts'), 0)

    async def test_alipay_schedule_revert_prevents_submit(self):
        await self.page.set_content('''<label><input type="radio" checked>定时发布</label>
            <input placeholder="请选择日期" value="2000-01-01 00:00">
            <button onclick="window.posts++">确认发布</button><script>window.posts=0</script>''')
        scheduled = (datetime.now(timezone.utc) + timedelta(days=1)).replace(second=0, microsecond=0)
        uploader = AlipayVideo('Title', 'unused', [], 'unused', publish_date=scheduled)
        with self.assertRaisesRegex(RuntimeError, '定时'):
            await uploader.submit(self.page, timeout=0.3)
        self.assertEqual(await self.page.evaluate('window.posts'), 0)

    async def test_alipay_immediate_radio_prevents_scheduled_submit(self):
        scheduled = (datetime.now(timezone(timedelta(hours=8))) + timedelta(days=1)).replace(second=0, microsecond=0)
        await self.page.set_content(f'''<label><input type="radio" name="mode" checked>立即发布</label>
            <label><input type="radio" name="mode">定时发布</label>
            <input placeholder="请选择日期" value="{scheduled:%Y-%m-%d %H:%M}">
            <button onclick="window.posts++">确认发布</button><script>window.posts=0</script>''')
        uploader = AlipayVideo('Title', 'unused', [], 'unused', publish_date=scheduled)
        with self.assertRaisesRegex(RuntimeError, '定时'):
            await uploader.submit(self.page, timeout=0.3)
        self.assertEqual(await self.page.evaluate('window.posts'), 0)

    async def test_alipay_calendar_must_accept_time(self):
        await self.page.set_content('''<label><input type="radio" checked>定时发布</label>
            <input placeholder="请选择日期" onfocus="document.querySelector('#picker').hidden=false">
            <div id="picker" class="antd5-picker-dropdown" hidden>
              <button onclick="document.querySelector('input[placeholder]').value='';this.parentElement.hidden=true">确定</button>
            </div><button onclick="window.posts++">确认发布</button><script>window.posts=0</script>''')
        scheduled = (datetime.now(timezone.utc) + timedelta(days=1)).replace(second=0, microsecond=0)
        uploader = AlipayVideo('Title', 'unused', [], 'unused', publish_date=scheduled)
        with self.assertRaisesRegex(RuntimeError, '定时'):
            await uploader.apply_schedule(self.page, timeout=500)
        self.assertEqual(await self.page.evaluate('window.posts'), 0)

    async def test_alipay_valid_schedule_submits_once(self):
        scheduled = (datetime.now(timezone(timedelta(hours=8))) + timedelta(days=1)).replace(second=0, microsecond=0)
        await self.page.set_content(f'''<label><input type="radio" checked>定时发布</label>
            <input placeholder="请选择日期" value="{scheduled:%Y-%m-%d %H:%M}">
            <button onclick="window.posts++;document.querySelector('#success').hidden=false">确认发布</button>
            <h2 id="success" hidden>提交成功</h2><script>window.posts=0</script>''')
        uploader = AlipayVideo('Title', 'unused', [], 'unused', publish_date=scheduled)
        await uploader.submit(self.page, timeout=1)
        self.assertEqual(await self.page.evaluate('window.posts'), 1)

    async def test_alipay_schedule_expiring_during_upload_prevents_submit(self):
        await self.page.set_content('<button onclick="window.posts++">确认发布</button><script>window.posts=0</script>')
        uploader = AlipayVideo('Title', 'unused', [], 'unused')
        uploader.publish_date = datetime.now(timezone.utc) + timedelta(minutes=10)
        with self.assertRaises(ValueError):
            await uploader.submit(self.page, timeout=0.3)
        self.assertEqual(await self.page.evaluate('window.posts'), 0)

    async def test_alipay_confirms_default_cover_without_image(self):
        await self.page.set_content('''
            <button onclick="window.posts++">确认发布</button>
            <div class="antd5-modal" hidden><button>确认</button></div>
            <button onclick="document.querySelector('#cover').hidden=false">上传封面</button>
            <div id="cover" class="antd5-modal" role="dialog" hidden>
              <div class="antd5-modal-body">默认视频帧</div>
              <button onclick="window.covers++;this.parentElement.hidden=true">确 认</button></div>
            <script>window.posts=0;window.covers=0</script>''')
        uploader = AlipayVideo('Title', 'unused', [], 'unused')
        await uploader.upload_thumbnail(self.page)
        self.assertEqual(await self.page.evaluate('[window.covers,window.posts]'), [1, 0])

    async def test_alipay_success_dialog_does_not_click_publish_another(self):
        await self.page.set_content('''
            <button onclick="document.querySelector('#result').hidden=false">确认发布</button>
            <div id="result" class="antd5-modal" role="dialog" hidden><h2>发布成功</h2>
              <button onclick="window.again++;this.parentElement.hidden=true">继续发布</button></div>
            <script>window.again=0</script>''')
        uploader = AlipayVideo('Title', 'unused', [], 'unused')
        await uploader.submit(self.page, timeout=0.5)
        self.assertEqual(await self.page.evaluate('window.again'), 0)

    async def test_alipay_does_not_accept_hidden_success(self):
        await self.page.set_content('<button>确认发布</button><h2 hidden>发布成功</h2>')
        uploader = AlipayVideo('Title', 'unused', [], 'unused')
        with self.assertRaisesRegex(RuntimeError, '未返回发布成功'):
            await uploader.submit(self.page, timeout=0.3)

    async def test_alipay_waits_for_default_cover_to_be_ready(self):
        await self.page.set_content('''
            <button onclick="document.querySelector('#cover').hidden=false;
              setTimeout(()=>document.querySelector('#done').disabled=false,200)">上传封面</button>
            <div id="cover" class="antd5-modal" role="dialog" hidden>
              <button id="done" disabled onclick="window.covers++;this.parentElement.hidden=true">确定</button></div>
            <script>window.covers=0</script>''')
        uploader = AlipayVideo('Title', 'unused', [], 'unused')
        await uploader.upload_thumbnail(self.page)
        self.assertEqual(await self.page.evaluate('window.covers'), 1)

    async def test_alipay_does_not_ignore_failed_cover_confirmation(self):
        await self.page.set_content('''<button onclick="document.querySelector('#cover').hidden=false">上传封面</button>
            <div id="cover" class="antd5-modal" role="dialog" hidden><button>取消</button></div>''')
        uploader = AlipayVideo('Title', 'unused', [], 'unused')
        with self.assertRaisesRegex(RuntimeError, '封面.*未确认'):
            await uploader.upload_thumbnail(self.page, timeout=400)

    async def test_alipay_requires_cover_dialog_to_close_after_confirming(self):
        await self.page.set_content('''<button onclick="document.querySelector('#cover').hidden=false">上传封面</button>
            <div id="cover" class="antd5-modal" role="dialog" hidden>
              <button onclick="window.clicks++">确认</button></div><script>window.clicks=0</script>''')
        uploader = AlipayVideo('Title', 'unused', [], 'unused')
        with self.assertRaisesRegex(RuntimeError, '封面.*未确认'):
            await uploader.upload_thumbnail(self.page, timeout=400)
        self.assertEqual(await self.page.evaluate('window.clicks'), 1)

    async def test_alipay_custom_cover_still_uploads_then_confirms(self):
        import tempfile
        await self.page.set_content('''
            <button onclick="document.querySelector('#cover').hidden=false">上传封面</button>
            <div id="cover" class="antd5-modal" role="dialog" hidden>
              <div class="antd5-modal-body"><button>上传封面</button><button>上传图片</button>
                <input type="file" accept="image/png"></div>
              <button onclick="window.files=document.querySelector('input').files.length;
                this.parentElement.hidden=true">完 成</button></div>''')
        with tempfile.NamedTemporaryFile(suffix='.png') as cover:
            cover.write(b'test image fixture')
            cover.flush()
            uploader = AlipayVideo('Title', 'unused', [], 'unused', thumbnail_path=cover.name)
            await uploader.upload_thumbnail(self.page)
        self.assertEqual(await self.page.evaluate('window.files'), 1)

    async def test_publish_button_skips_hidden_and_disabled_duplicates(self):
        await self.page.set_content('''<button data-testid="tweetButton" hidden>Post</button>
            <button data-testid="tweetButton" disabled>Post</button>
            <button data-testid="tweetButton" id="active">Post</button>''')
        button = await _wait_enabled(self.page.locator('[data-testid="tweetButton"]'), timeout=400)
        self.assertEqual(await button.get_attribute('id'), 'active')

    async def test_instagram_processing_waits_at_least_fifteen_minutes(self):
        uploader = InstagramWebVideo('Title', 'unused', [], 'unused')
        file_input = SimpleNamespace(set_input_files=AsyncMock())
        success = SimpleNamespace(is_visible=AsyncMock(return_value=True))
        with (
            patch.object(uploader, 'open_composer', AsyncMock(return_value=file_input)),
            patch.object(uploader, 'prepare_caption', AsyncMock()),
            patch.object(uploader, 'submit_caption', AsyncMock()) as click,
            patch('uploader.web_publishers._first_visible', AsyncMock(return_value=success)) as wait,
        ):
            await uploader.publish(self.page)
        self.assertGreaterEqual(wait.call_args.kwargs['timeout'], 900000)
        self.assertGreaterEqual(click.call_args.kwargs['timeout'], 900000)
        self.assertGreaterEqual(file_input.set_input_files.call_args.kwargs['timeout'], 900000)

    async def test_instagram_recognizes_localized_completion_dialog(self):
        uploader = InstagramWebVideo('Title', 'unused', [], 'unused')
        for message in ('分享了 Reels', '你的 Reels 已分享。', 'Your reel has been shared'):
            await self.page.set_content(f'<div role="dialog"><h2>{message}</h2><button>完成</button></div>')
            await uploader.wait_share_result(self.page, timeout=500)

    async def test_instagram_composer_input_wait_has_fifteen_minute_budget(self):
        from unittest.mock import Mock
        create = SimpleNamespace(click=AsyncMock())
        upload = SimpleNamespace(wait_for=AsyncMock())
        later = SimpleNamespace(click=AsyncMock())
        page = Mock(goto=AsyncMock())
        page.get_by_role.return_value = later
        page.locator.return_value = SimpleNamespace(first=upload)
        uploader = InstagramWebVideo('title', 'unused', [], 'unused')
        with patch('uploader.web_publishers._first_visible', AsyncMock(return_value=create)):
            self.assertIs(await uploader.open_composer(page), upload)
        create.click.assert_awaited_once_with(timeout=900000)
        upload.wait_for.assert_awaited_once_with(state='attached', timeout=900000)

    async def test_instagram_delayed_composer_loads_without_reopening(self):
        html = '''<button onclick="this.remove()">以后再说</button>
            <input type="file" accept="image/jpeg">
            <button onclick="window.opens++;setTimeout(() => {
              document.querySelector('#composer').innerHTML='&lt;input type=file accept=video/mp4&gt;';
            }, 700)"><svg aria-label="新帖子" width="24" height="24"></svg></button>
            <div id="composer" role="dialog">Loading...</div><script>window.opens=0</script>'''
        await self.page.route('**/*', lambda route: route.fulfill(body=html, content_type='text/html; charset=utf-8'))
        uploader = InstagramWebVideo('title', 'unused', [], 'unused')
        file_input = await uploader.open_composer(self.page, timeout=5000)
        self.assertEqual(await file_input.get_attribute('accept'), 'video/mp4')
        self.assertEqual(await self.page.evaluate('window.opens'), 1)

    async def test_instagram_stuck_composer_does_not_upload_or_submit(self):
        html = '''<button onclick="this.remove()">以后再说</button>
            <button onclick="window.opens++"><svg aria-label="新帖子" width="24" height="24"></svg></button>
            <div role="dialog">Loading...</div><script>window.opens=0</script>'''
        await self.page.route('**/*', lambda route: route.fulfill(body=html, content_type='text/html; charset=utf-8'))
        uploader = InstagramWebVideo('title', 'unused', [], 'unused')
        open_composer = uploader.open_composer
        async def bounded_open(page):
            return await open_composer(page, timeout=500)
        with patch.object(uploader, 'open_composer', side_effect=bounded_open), \
             patch.object(uploader, 'prepare_caption', AsyncMock()) as caption, \
             patch.object(uploader, 'submit_caption', AsyncMock()) as submit:
            with self.assertRaisesRegex(RuntimeError, '视频尚未上传或发布'):
                await uploader.publish(self.page)
        caption.assert_not_awaited()
        submit.assert_not_awaited()
        self.assertEqual(await self.page.evaluate('window.opens'), 1)
        self.assertEqual(uploader._publish_stage, '等待新建帖子加载上传控件')

    async def test_instagram_does_not_accept_background_or_hidden_success(self):
        uploader = InstagramWebVideo('Title', 'unused', [], 'unused')
        await self.page.set_content('<p>你的 Reels 已分享。</p><div role="dialog" hidden>分享了 Reels</div>'
                                    '<div role="dialog">正在分享</div>')
        with self.assertRaises(TimeoutError):
            await uploader.wait_share_result(self.page, timeout=300)

    async def test_x_posts_from_active_composer_once_not_background(self):
        html = '''<div data-testid="tweetTextarea_0" contenteditable="true" hidden></div>
            <button data-testid="tweetButtonInline" onclick="window.background++">Post</button>
            <div role="dialog"><div data-testid="tweetTextarea_0" contenteditable="true"></div>
              <input type="file" data-testid="fileInput">
              <button data-testid="tweetButton" hidden>Post</button>
              <button data-testid="tweetButton" onclick="window.posts++;this.parentElement.remove()">Post</button>
            </div><script>window.posts=0;window.background=0</script>'''
        await self.page.route('**/*', lambda route: route.fulfill(body=html, content_type='text/html; charset=utf-8'))
        uploader = XWebVideo('Title', 'unused', [], 'unused')
        uploader.file_path = {'name': 'test.mp4', 'mimeType': 'video/mp4', 'buffer': b'test'}
        import asyncio
        await asyncio.wait_for(uploader.publish(self.page), timeout=5)
        self.assertEqual(await self.page.evaluate('[window.posts,window.background]'), [1, 0])

    async def test_facebook_localized_next_page_and_share(self):
        html = '''<input type="file"><button hidden>下一页</button>
            <button id="next" onclick="this.remove();document.querySelector('#caption').hidden=false;
              document.querySelector('#share').hidden=false">下一页</button>
            <div id="caption" contenteditable="true" role="textbox" hidden></div>
            <button id="share" hidden onclick="document.querySelector('#caption').remove();
              this.remove();document.body.insertAdjacentHTML('beforeend','<p>Reel published</p>')">分享</button>'''
        await self.page.route('**/*', lambda route: route.fulfill(body=html, content_type='text/html; charset=utf-8'))
        uploader = FacebookWebVideo('Title', 'unused', [], 'unused')
        uploader.file_path = {'name': 'test.mp4', 'mimeType': 'video/mp4', 'buffer': b'test'}
        # Keep a broken selector from taking minutes in a regression test.
        import uploader.web_publishers as module
        real_click = module._click_text
        async def fast_click(page, labels, timeout=30000):
            return await real_click(page, labels, timeout=500)
        with patch.object(module, '_click_text', fast_click):
            await uploader.publish(self.page)
        self.assertTrue(await self.page.get_by_text('Reel published').is_visible())

    async def test_instagram_opens_composer_and_ignores_avatar_input(self):
        html = '''<button onclick="this.remove()">以后再说</button>
            <input type="file" accept="image/jpeg">
            <button onclick="document.querySelector('#composer').innerHTML =
                '&lt;input type=file accept=video/mp4&gt;'">
                <svg aria-label="新帖子" width="24" height="24"></svg>
            </button><div id="composer" role="dialog"></div>'''
        await self.page.route("**/*", lambda route: route.fulfill(body=html, content_type="text/html; charset=utf-8"))
        uploader = InstagramWebVideo("title", "unused", [], "unused")
        file_input = await uploader.open_composer(self.page)
        self.assertEqual(self.page.url, "https://www.instagram.com/")
        self.assertEqual(await file_input.get_attribute("accept"), "video/mp4")

    async def test_tiktok_continues_after_navigation_timeout_with_ready_chinese_form(self):
        await self.page.set_content('''<input type="file" accept="video/*">
            <button>选择视频</button><button>发布</button>
            <div contenteditable="true" role="textbox">old title</div>''')
        wrapper = SimpleNamespace(
            goto=AsyncMock(side_effect=PlaywrightTimeoutError("slow resource")),
            url="https://www.tiktok.com/tiktokstudio/upload",
            frames=self.page.frames,
        )
        uploader = TiktokVideo("new title", "unused", [], 0, "unused")
        file_input = await uploader.open_upload_page(wrapper)
        self.assertEqual(await file_input.get_attribute("accept"), "video/*")
        await uploader.add_title_tags(self.page)
        self.assertIn("new title", await self.page.get_by_role("textbox").inner_text())
        self.assertNotIn("old title", await self.page.get_by_role("textbox").inner_text())
        self.assertEqual(await uploader.publish_button().inner_text(), "发布")

    async def test_tiktok_finds_video_input_inside_iframe(self):
        await self.page.set_content('''<iframe srcdoc='<input type="file" accept="video/mp4">'></iframe>''')
        wrapper = SimpleNamespace(goto=AsyncMock(), url="https://www.tiktok.com/tiktokstudio/upload", frames=self.page.frames)
        uploader = TiktokVideo("title", "unused", [], 0, "unused")
        file_input = await uploader.open_upload_page(wrapper)
        self.assertEqual(await file_input.get_attribute("accept"), "video/mp4")

    async def test_tiktok_finds_extension_input_without_selecting_cover(self):
        await self.page.set_content('''<input type=file accept="image/*">
            <input id=video type=file accept=".MP4, .MOV">''')
        wrapper = SimpleNamespace(goto=AsyncMock(), url="https://www.tiktok.com/tiktokstudio/upload", frames=self.page.frames)
        uploader = TiktokVideo("title", "unused", [], 0, "unused")
        file_input = await uploader.open_upload_page(wrapper, timeout=1000)
        self.assertEqual(await file_input.get_attribute("id"), "video")

    async def test_tiktok_select_file_creates_input_lazily(self):
        await self.page.set_content('''<script>window.choices=0</script>
            <button onclick="window.choices++;const input=document.createElement('input');
              input.type='file';input.hidden=true;document.body.append(input);input.click()">选择文件</button>''')
        wrapper = SimpleNamespace(goto=AsyncMock(), url="https://www.tiktok.com/tiktokstudio/upload", frames=self.page.frames,
                                  expect_file_chooser=self.page.expect_file_chooser)
        uploader = TiktokVideo("title", "unused", [], 0, "unused")
        file_input = await uploader.open_upload_page(wrapper, timeout=1000)
        await file_input.set_input_files({"name": "fixture.mp4", "mimeType": "video/mp4", "buffer": b"fixture"})
        self.assertEqual(await file_input.evaluate("el=>el.files[0].name"), "fixture.mp4")
        self.assertEqual(await self.page.evaluate("window.choices"), 1)

    async def test_tiktok_ignores_image_only_input(self):
        await self.page.set_content('<input type=file accept="image/*">')
        wrapper = SimpleNamespace(goto=AsyncMock(), url="https://www.tiktok.com/tiktokstudio/upload", frames=self.page.frames)
        uploader = TiktokVideo("title", "unused", [], 0, "unused")
        with self.assertRaisesRegex(TimeoutError, "视频上传控件"):
            await uploader.open_upload_page(wrapper, timeout=300)

    async def test_tiktok_rejects_image_chooser(self):
        await self.page.set_content('''<input id=cover hidden type=file accept="image/*">
            <button onclick="document.querySelector('#cover').click()">Select file</button>''')
        wrapper = SimpleNamespace(goto=AsyncMock(), url="https://www.tiktok.com/tiktokstudio/upload", frames=self.page.frames,
                                  expect_file_chooser=self.page.expect_file_chooser)
        uploader = TiktokVideo("title", "unused", [], 0, "unused")
        with self.assertRaisesRegex(RuntimeError, "未打开视频上传控件"):
            await uploader.open_upload_page(wrapper, timeout=1000)

    async def test_instagram_reels_notice_and_chinese_continue_steps(self):
        await self.page.set_content('''
            <div role="dialog">视频帖现在会以 Reels 的形式分享
              <button onclick="this.parentElement.remove()">确定</button></div>
            <div id="crop" role="dialog"><button onclick="this.parentElement.remove();
              document.querySelector('#edit').hidden=false">继续</button></div>
            <div id="edit" role="dialog" hidden><button onclick="this.parentElement.remove();
              document.querySelector('#caption').hidden=false">继续</button></div>
            <div id="caption" role="dialog" hidden>
              <div role="textbox" contenteditable="true"></div></div>''')
        uploader = InstagramWebVideo("Title", "unused", ["tag"], "unused")
        editor = await uploader.prepare_caption(self.page)
        self.assertEqual((await editor.inner_text()).split(), ["Title", "#tag"])

    async def test_youtube_confirms_matching_public_row_after_completion_dialog(self):
        await self.page.set_content('''
            <a href="https://youtube.com/shorts/abc123">视频链接</a>
            <button id="done-button" onclick="this.disabled=true;
              document.querySelector('#result').hidden=false">发布</button>
            <div id="result" role="dialog" hidden>视频已发布
              <button onclick="this.parentElement.remove();
                document.querySelector('#row').hidden=false">关闭</button></div>
            <div role="row" id="row" hidden>
              <a href="https://studio.youtube.com/video/abc123/edit">Title</a>
              <span>公开</span></div>''')
        uploader = YouTubeVideo("Title", "unused", [], "unused")
        self.assertTrue(callable(getattr(uploader, "publish_and_confirm", None)),
                        "YouTube lacks final-result verification")
        url = await uploader.publish_and_confirm(self.page, timeout=1500)
        self.assertEqual(url, "https://youtube.com/shorts/abc123")
        self.assertEqual(await self.page.get_by_role("dialog").count(), 0)

    async def test_youtube_does_not_accept_private_row_for_public_request(self):
        await self.page.set_content('''
            <a href="https://youtu.be/abc123">视频链接</a>
            <button id="done-button">发布</button>
            <div role="row"><a href="/video/abc123/edit">Title</a><span>私享</span></div>''')
        uploader = YouTubeVideo("Title", "unused", [], "unused")
        self.assertTrue(callable(getattr(uploader, "publish_and_confirm", None)),
                        "YouTube lacks final-result verification")
        with self.assertRaisesRegex(TimeoutError, "未确认"):
            await uploader.publish_and_confirm(self.page, timeout=400)

    async def test_xhs_clicks_non_button_publish_control_once(self):
        await self.page.route("https://creator.xiaohongshu.com/**", lambda route:
                              route.fulfill(body="发布成功"))
        await self.page.set_content('''<button>发布笔记</button>
            <div class="ProseMirror" contenteditable="true">#自动发布</div>
            <div onclick="location.href='https://creator.xiaohongshu.com/publish/success'">发布</div>''')
        uploader = XiaoHongShuVideo("Title", "unused", [], None, "unused")
        self.assertTrue(callable(getattr(uploader, "submit_and_confirm", None)),
                        "XHS requires semantic publish selection and bounded confirmation")
        # Allow loaded Windows CI runners time to complete the intercepted navigation.
        await uploader.submit_and_confirm(self.page, timeout=5000)
        self.assertIn("/publish/success", self.page.url)

    async def test_xhs_unconfirmed_submission_is_not_repeated(self):
        await self.page.set_content('''<div id="count">0</div>
            <div onclick="let c=document.querySelector('#count'); c.textContent=+c.textContent+1">发布</div>''')
        uploader = XiaoHongShuVideo("Title", "unused", [], None, "unused")
        self.assertTrue(callable(getattr(uploader, "submit_and_confirm", None)))
        with self.assertRaisesRegex(Exception, "未确认"):
            await uploader.submit_and_confirm(self.page, timeout=400)
        self.assertEqual(await self.page.locator("#count").inner_text(), "1")

    async def test_xhs_waits_for_upload_without_visible_file_input(self):
        await self.page.set_content('''<input class="upload-input" type="file" hidden>
            <span class="video-plugin-title-action">重新上传</span>''')
        uploader = XiaoHongShuVideo("Title", "unused", [], None, "unused")
        self.assertTrue(callable(getattr(uploader, "wait_video_ready", None)))
        await uploader.wait_video_ready(self.page, timeout=400)

    async def test_xhs_publishes_through_closed_shadow_button_after_enabled(self):
        await self.page.route("https://creator.xiaohongshu.com/**", lambda route:
                              route.fulfill(body="发布成功"))
        await self.page.set_content('''<xhs-publish-btn submit-text="发布"></xhs-publish-btn>
            <script>const root=document.querySelector('xhs-publish-btn').attachShadow({mode:'closed'});
              root.innerHTML='<button>暂存离开</button><button disabled aria-disabled="true">发布</button>';
              const publish=root.querySelectorAll('button')[1];
              publish.onclick=()=>location.href='https://creator.xiaohongshu.com/publish/success';
              setTimeout(()=>{publish.disabled=false;publish.setAttribute('aria-disabled','false')},200);
            </script>''')
        uploader = XiaoHongShuVideo("Title", "unused", [], None, "unused")
        await uploader.submit_and_confirm(self.page, timeout=2000)
        self.assertIn('/publish/success', self.page.url)

    async def test_xhs_does_not_click_disabled_shadow_button(self):
        await self.page.set_content('''<xhs-publish-btn submit-text="发布"></xhs-publish-btn>
            <script>const root=document.querySelector('xhs-publish-btn').attachShadow({mode:'closed'});
              root.innerHTML='<button disabled aria-disabled="true">发布</button>';
              window.clicks=0;root.querySelector('button').onclick=()=>window.clicks++;</script>''')
        uploader = XiaoHongShuVideo("Title", "unused", [], None, "unused")
        with self.assertRaisesRegex(TimeoutError, '不可用'):
            await uploader.submit_and_confirm(self.page, timeout=400)
        self.assertEqual(await self.page.evaluate('window.clicks'), 0)
