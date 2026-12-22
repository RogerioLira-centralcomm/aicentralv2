"""The public tag leaves compressed, with an identifier that changes with the file."""
import gzip
import os

from aicentralv2.cadu_connect.tag_files import gzip_static


def test_compressed_copy_follows_the_file(tmp_path):
    tag = tmp_path / 'tag.js'
    tag.write_text('var a=1;' * 200)
    body, etag = gzip_static(str(tag))
    assert gzip.decompress(body).decode() == tag.read_text() and len(body) < 200
    assert gzip_static(str(tag)) == (body, etag)
    tag.write_text('var b=2;' * 201)
    os.utime(tag, ns=(1, 1))
    renewed, other = gzip_static(str(tag))
    assert gzip.decompress(renewed).decode() == tag.read_text() and other != etag


def test_missing_file_falls_back_to_the_plain_answer(tmp_path):
    assert gzip_static(str(tmp_path / 'nada.js')) is None


def test_public_address_serves_the_compressed_tag_and_answers_304():
    from tests.shared_app import get_app
    client = get_app().test_client()
    packed = client.get('/v1/supertag.js', headers={'Accept-Encoding': 'gzip, br'})
    plain = client.get('/v1/supertag.js', headers={'Accept-Encoding': 'identity'})
    assert packed.status_code == plain.status_code == 200
    assert packed.headers['Content-Encoding'] == 'gzip' and 'Content-Encoding' not in plain.headers
    assert gzip.decompress(packed.data) == plain.data and len(packed.data) < 9 * 1024
    for answer in (packed, plain):
        assert 'Accept-Encoding' in answer.headers['Vary'] and 'max-age=3600' in answer.headers['Cache-Control']
        assert answer.mimetype == 'application/javascript'
    again = client.get('/v1/supertag.js', headers={'Accept-Encoding': 'gzip', 'If-None-Match': packed.headers['ETag']})
    assert again.status_code == 304 and not again.data
