"""Stage only the Iris agent, using a separate receipt from earlier overlays."""

from build_reply_filter_packet import REPO, main

if __name__ == '__main__':
    main('iris-expression-v1', REPO / 'iris/private/expression-staging')
